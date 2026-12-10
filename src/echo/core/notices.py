"""Tell the user, out loud and once, when a cloud service is limited or failing.

Engines report usage headers after each successful request (early warning when a
daily quota is nearly used up). Fallback wrappers report failures, together with
the backup that took over, so the message can say what Echo is doing about it.
The orchestrator drains pending messages and speaks them before its next reply.
Each (service, kind) is announced at most once per session.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

log = logging.getLogger("echo.notices")


class FailureKind(StrEnum):
    RATE_LIMIT_MINUTE = "rate_limit_minute"
    RATE_LIMIT_DAY = "rate_limit_day"
    AUTH = "auth"
    NETWORK = "network"
    TIMEOUT = "timeout"
    OTHER = "other"


@dataclass(frozen=True)
class Failure:
    kind: FailureKind
    reset_seconds: float | None = None
    detail: str = ""


_DURATION = re.compile(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m(?!s))?(?:(\d+(?:\.\d+)?)s)?"
                       r"(?:(\d+(?:\.\d+)?)ms)?$")


def provider_from_url(base_url: str | None) -> str:
    """Human name for an OpenAI-compatible endpoint, for spoken messages."""
    url = (base_url or "").lower()
    for needle, name in (("groq", "Groq"), ("openrouter", "OpenRouter"),
                         ("googleapis", "Gemini"), ("localhost", "the local model")):
        if needle in url:
            return name
    return "OpenAI" if not url or "openai.com" in url else "the cloud service"


def parse_duration(text: str | None) -> float | None:
    """Groq/HTTP style durations: '20m9.6s', '577ms', '43.2s', '1h', or plain seconds '30'."""
    if not text:
        return None
    text = text.strip()
    try:
        return float(text)
    except ValueError:
        pass
    m = _DURATION.match(text)
    if not m or not any(m.groups()):
        return None
    h, mins, s, ms = (float(g) if g else 0.0 for g in m.groups())
    return h * 3600 + mins * 60 + s + ms / 1000


def describe_wait(seconds: float | None) -> str:
    if seconds is None:
        return ""
    if seconds < 60:
        return "in under a minute"
    if seconds < 3600:
        minutes = round(seconds / 60)
        return f"in about {minutes} minute{'s' if minutes != 1 else ''}"
    hours = round(seconds / 3600)
    return f"in about {hours} hour{'s' if hours != 1 else ''}"


def _root_cause(exc: BaseException) -> BaseException:
    """Our wrappers raise SpeechServiceError/BrainError `from` the real error; look through."""
    seen = set()
    while exc.__cause__ is not None and id(exc) not in seen:
        seen.add(id(exc))
        exc = exc.__cause__
    return exc


def _seconds_to_utc_midnight(now: dt.datetime | None = None) -> float:
    now = now or dt.datetime.now(dt.UTC)
    midnight = (now + dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return (midnight - now).total_seconds()


def classify(exc: BaseException) -> Failure:
    """Work out what went wrong without importing any provider SDK."""
    root = _root_cause(exc)
    name = type(root).__name__
    status = getattr(root, "status_code", None)
    message = str(root)
    lowered = message.lower()

    if status == 429 or "ratelimit" in name.lower() or "rate limit" in lowered:
        headers: Mapping[str, str] = getattr(getattr(root, "response", None), "headers", {}) or {}
        reset = parse_duration(headers.get("retry-after"))
        daily = any(k in lowered for k in ("per day", "per-day", "(rpd)", "(tpd)", "daily"))
        if reset is None:  # Groq also puts it in the message: "Please try again in 7m12.5s."
            m = re.search(r"try again in ([0-9hms.]+)", message)
            reset = parse_duration(m.group(1).rstrip(".")) if m else None
        if reset is None and "free-models-per-day" in lowered:  # OpenRouter: midnight UTC
            reset = _seconds_to_utc_midnight()
        kind = FailureKind.RATE_LIMIT_DAY if daily else FailureKind.RATE_LIMIT_MINUTE
        return Failure(kind, reset, message[:200])
    if status in (401, 403) or "authentication" in name.lower() or "invalid api key" in lowered:
        return Failure(FailureKind.AUTH, None, message[:200])
    if "timeout" in name.lower() or "timed out" in lowered:
        return Failure(FailureKind.TIMEOUT, None, message[:200])
    if "connection" in name.lower() or "connect" in lowered or "network" in lowered:
        return Failure(FailureKind.NETWORK, None, message[:200])
    return Failure(FailureKind.OTHER, None, message[:200])


class ServiceNotices:
    def __init__(self, spoken: bool = True, usage_warning: float = 0.1) -> None:
        self.spoken = spoken
        self.usage_warning = usage_warning
        self._announced: set[tuple[str, str]] = set()
        self._pending: list[str] = []

    # -- reporting -------------------------------------------------------------------
    def report_failure(self, service: str, exc: BaseException, fallback: str | None) -> Failure:
        failure = classify(exc)
        log.warning("%s failed (%s); %s. %s", service, failure.kind,
                    f"using {fallback}" if fallback else "no backup left", failure.detail)
        key = (service, failure.kind.value)
        if key not in self._announced:
            self._announced.add(key)
            self._queue(self._failure_message(service, failure, fallback))
        return failure

    def report_usage(self, service: str, headers: Mapping[str, str] | None) -> None:
        """Groq: x-ratelimit-*-requests is the DAILY request quota."""
        if not headers:
            return
        try:
            limit = int(headers.get("x-ratelimit-limit-requests", 0))
            remaining = int(headers.get("x-ratelimit-remaining-requests", -1))
        except (TypeError, ValueError):
            return
        if limit <= 0 or remaining < 0:
            return
        log.debug("%s quota: %d/%d requests left", service, remaining, limit)
        key = (service, "quota_low")
        if remaining <= limit * self.usage_warning and key not in self._announced:
            self._announced.add(key)
            reset = describe_wait(parse_duration(headers.get("x-ratelimit-reset-requests")))
            log.warning("%s quota low: %d of %d requests left", service, remaining, limit)
            self._queue(f"Heads up: I have about {remaining} of today's {limit} free "
                        f"{service} requests left." + (f" It refills {reset}." if reset else ""))

    # -- delivery --------------------------------------------------------------------
    def drain(self) -> list[str]:
        messages, self._pending = self._pending, []
        return messages if self.spoken else []

    def _queue(self, message: str) -> None:
        log.info("notice: %s", message)
        self._pending.append(message)

    @staticmethod
    def _failure_message(service: str, failure: Failure, fallback: str | None) -> str:
        then = f", so I'm using {fallback} for now" if fallback else ""
        wait = describe_wait(failure.reset_seconds)
        match failure.kind:
            case FailureKind.RATE_LIMIT_DAY:
                head = f"Heads up: I've used up today's free {service} limit{then}."
                if failure.reset_seconds is not None and failure.reset_seconds < 3600:
                    # A rolling daily limit: a little frees up soon, then runs out again.
                    return head + f" A little frees up {wait}, but it may run out again soon."
                return head + (f" It resets {wait}." if wait else "")
            case FailureKind.RATE_LIMIT_MINUTE:
                head = f"Heads up: {service} is rate limiting me for a moment{then}."
                return head + (f" It should clear {wait}." if wait else "")
            case FailureKind.AUTH:
                return (f"Heads up: my {service} key was rejected{then}. "
                        "Please check the key in the dot env file.")
            case FailureKind.NETWORK:
                return f"Heads up: I can't reach {service}. Check the internet connection{then}."
            case FailureKind.TIMEOUT:
                return f"Heads up: {service} is responding slowly{then}."
            case _:
                return f"Heads up: {service} had a problem{then}."
