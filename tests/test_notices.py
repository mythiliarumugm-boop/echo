from __future__ import annotations

from types import SimpleNamespace

import pytest

from echo.brain.fallback import FallbackBrain
from echo.brain.rules import RuleBasedBrain
from echo.core.conversation import Conversation
from echo.core.notices import (
    FailureKind,
    ServiceNotices,
    classify,
    describe_wait,
    parse_duration,
    provider_from_url,
)
from echo.core.orchestrator import Assistant
from echo.errors import BrainError, SpeechServiceError
from echo.speech.audio import AudioClip
from echo.speech.stt.fallback import FallbackSpeechToText
from tests.conftest import RecordingOutput, ScriptedInput


class RateLimitError(Exception):
    """Same shape as openai.RateLimitError: status_code + response.headers."""

    def __init__(self, message, headers=None):
        super().__init__(message)
        self.status_code = 429
        self.response = SimpleNamespace(headers=headers or {})


class AuthenticationError(Exception):
    status_code = 401


class APIConnectionError(Exception):
    pass


GROQ_DAILY = ("Error code: 429 - Rate limit reached for model `openai/gpt-oss-120b` on requests "
              "per day (RPD): Limit 1000, Used 1000, Requested 1. Please try again in 7m12.5s.")
GROQ_MINUTE = ("Error code: 429 - Rate limit reached for model `openai/gpt-oss-120b` on tokens "
               "per minute (TPM): Limit 8000, Used 7900. Please try again in 1.2s.")


def wrapped(exc: Exception, wrapper=BrainError) -> Exception:
    """Echo's engines raise their own error `from` the SDK error."""
    try:
        raise wrapper("I'm having trouble reaching my language model.") from exc
    except wrapper as outer:
        return outer


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("20m9.6s", 1209.6), ("577ms", 0.577), ("43.2s", 43.2), ("1h", 3600), ("30", 30),
     ("", None), (None, None), ("soon", None)],
)
def test_parse_duration(text, seconds):
    assert parse_duration(text) == (pytest.approx(seconds) if seconds is not None else None)


def test_describe_wait():
    assert describe_wait(20) == "in under a minute"
    assert describe_wait(432.5) == "in about 7 minutes"
    assert describe_wait(7200) == "in about 2 hours"
    assert describe_wait(None) == ""


def test_provider_from_url():
    assert provider_from_url("https://api.groq.com/openai/v1") == "Groq"
    assert provider_from_url("https://openrouter.ai/api/v1") == "OpenRouter"
    assert provider_from_url("") == "OpenAI"


def test_classify_groq_daily_limit_through_wrapper():
    f = classify(wrapped(RateLimitError(GROQ_DAILY)))
    assert f.kind is FailureKind.RATE_LIMIT_DAY and f.reset_seconds == pytest.approx(432.5)


def test_classify_minute_limit_prefers_retry_after_header():
    f = classify(RateLimitError(GROQ_MINUTE, headers={"retry-after": "3"}))
    assert f.kind is FailureKind.RATE_LIMIT_MINUTE and f.reset_seconds == 3


def test_classify_auth_network_timeout():
    assert classify(wrapped(AuthenticationError("Invalid API Key"))).kind is FailureKind.AUTH
    assert classify(APIConnectionError("Connection error.")).kind is FailureKind.NETWORK
    assert classify(TimeoutError("Request timed out.")).kind is FailureKind.TIMEOUT
    assert classify(ValueError("weird")).kind is FailureKind.OTHER


def test_failure_message_names_backup_and_reset_and_is_spoken_once():
    n = ServiceNotices()
    for _ in range(3):
        n.report_failure("Groq language model", wrapped(RateLimitError(GROQ_DAILY)),
                         "the OpenRouter language model")
    msgs = n.drain()
    assert msgs == ["Heads up: I've used up today's free Groq language model limit, so I'm "
                    "using the OpenRouter language model for now. A little frees up in about 7 "
                    "minutes, but it may run out again soon."]
    assert n.drain() == []


def test_different_kinds_and_services_are_announced_separately():
    n = ServiceNotices()
    n.report_failure("Groq language model", RateLimitError(GROQ_MINUTE), "x")
    n.report_failure("Groq language model", AuthenticationError("Invalid API Key"), "x")
    n.report_failure("Groq speech recognition", RateLimitError(GROQ_MINUTE), "y")
    msgs = n.drain()
    assert len(msgs) == 3 and "key was rejected" in msgs[1]


def test_usage_warning_when_daily_quota_low():
    n = ServiceNotices(usage_warning=0.1)
    ok = {"x-ratelimit-limit-requests": "1000", "x-ratelimit-remaining-requests": "986"}
    low = {"x-ratelimit-limit-requests": "1000", "x-ratelimit-remaining-requests": "95",
           "x-ratelimit-reset-requests": "2h1m"}
    n.report_usage("Groq language model", ok)
    assert n.drain() == []
    n.report_usage("Groq language model", low)
    n.report_usage("Groq language model", low)  # once only
    assert n.drain() == ["Heads up: I have about 95 of today's 1000 free Groq language model "
                         "requests left. It refills in about 2 hours."]


def test_usage_ignores_missing_or_bad_headers():
    n = ServiceNotices()
    n.report_usage("x", None)
    n.report_usage("x", {"x-ratelimit-limit-requests": "abc"})
    n.report_usage("x", {})
    assert n.drain() == []


def test_spoken_false_keeps_quiet():
    n = ServiceNotices(spoken=False)
    n.report_failure("Groq language model", RateLimitError(GROQ_MINUTE), "x")
    assert n.drain() == []


# --- integration with the fallback wrappers and the main loop -----------------------

class FailingBrain:
    service = "Groq language model"
    as_backup = "the Groq language model"

    def respond(self, conversation):
        raise wrapped(RateLimitError(GROQ_DAILY))


def test_fallback_brain_reports_and_assistant_speaks_notice_before_reply(executor):
    notices = ServiceNotices()
    brain = FallbackBrain(FailingBrain(), RuleBasedBrain(executor), notices)
    mouth = RecordingOutput()
    Assistant("Echo", ScriptedInput(["what time is it", "what time is it", "bye"]), mouth,
              brain, Conversation(), notices=notices).run()
    said = mouth.said[1:]  # skip the greeting
    assert said[0].startswith("Heads up: I've used up today's free Groq language model limit, "
                              "so I'm using offline keyword mode")
    assert said[1].startswith("It is")
    assert said[2].startswith("It is")  # second turn: no repeated notice
    assert said[3] == "Goodbye. Shutting down."


class STTEngine:
    def __init__(self, service, result=None, error=None):
        self.service = self.as_backup = service
        self.result, self.error = result, error

    def transcribe(self, clip):
        if self.error:
            raise wrapped(self.error, SpeechServiceError)
        return self.result


def test_fallback_stt_reports_next_engine():
    notices = ServiceNotices()
    stt = FallbackSpeechToText(
        [("groq", STTEngine("Groq speech recognition", error=RateLimitError(GROQ_MINUTE))),
         ("local", STTEngine("my offline speech engine", result="hello"))],
        notices,
    )
    assert stt.transcribe(AudioClip(b"", 16000)) == "hello"
    assert notices.drain() == [
        "Heads up: Groq speech recognition is rate limiting me for a moment, "
        "so I'm using my offline speech engine for now. It should clear in under a minute."
    ]


def test_openrouter_daily_limit_resets_at_midnight_utc():
    import datetime as dt

    from echo.core.notices import _seconds_to_utc_midnight

    f = classify(RateLimitError("Rate limit exceeded: free-models-per-day. Add 10 credits"))
    assert f.kind is FailureKind.RATE_LIMIT_DAY and 0 < f.reset_seconds <= 86400
    now = dt.datetime(2026, 12, 10, 22, 30, tzinfo=dt.UTC)
    assert _seconds_to_utc_midnight(now) == 90 * 60
