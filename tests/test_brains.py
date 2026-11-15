from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from echo.brain.fallback import FallbackBrain
from echo.brain.openai_brain import OpenAIBrain
from echo.brain.rules import UNKNOWN_REPLY, RuleBasedBrain
from echo.core.conversation import Conversation
from echo.errors import BrainError


def ask(brain, text):
    conv = Conversation()
    conv.add_user(text)
    return brain.respond(conv)


@pytest.mark.parametrize(
    ("utterance", "expected_start"),
    [
        ("what time is it", "It is"),
        ("what day is it today", "Today is"),
        ("search for python tutorials", "Searching Google for python tutorials"),
        ("search google for weather", "Searching Google for weather"),
        ("open youtube", "Opening youtube"),
        ("open notepad please", "Opening notepad"),
        ("who are you", "I am Echo"),
        ("hello", "Hello"),
        ("teleport me to mars", UNKNOWN_REPLY),
    ],
)
def test_rule_brain(executor, utterance, expected_start):
    assert ask(RuleBasedBrain(executor), utterance).startswith(expected_start)


def test_rule_brain_does_not_match_substrings(executor):
    # v0.1 matched "hi" inside "this" and "time" inside "sometimes".
    assert ask(RuleBasedBrain(executor), "this sometimes happens") == UNKNOWN_REPLY


# --- OpenAI brain with a fake client -------------------------------------------------


def _completion(content=None, tool_calls=None):
    msg = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


def _tool_call(call_id, name, args):
    return SimpleNamespace(
        id=call_id, function=SimpleNamespace(name=name, arguments=json.dumps(args))
    )


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make_brain(executor, registry, responses):
    client = FakeClient(responses)
    return OpenAIBrain(executor, registry, "test-model", "be brief", client=client), client


def test_openai_brain_plain_answer(executor, registry):
    brain, client = make_brain(executor, registry, [_completion("Hi there!")])
    assert ask(brain, "hey") == "Hi there!"
    req = client.requests[0]
    system = req["messages"][0]
    assert system["role"] == "system" and system["content"].startswith("be brief")
    assert "Current date and time:" in system["content"]  # the model knows today's date
    assert req["messages"][-1] == {"role": "user", "content": "hey"}
    assert {t["function"]["name"] for t in req["tools"]} >= {"get_time", "open_google_search"}


def test_openai_brain_runs_tools_then_answers(executor, registry, no_side_effects):
    brain, client = make_brain(
        executor,
        registry,
        [
            _completion(tool_calls=[_tool_call("c1", "open_google_search", {"query": "cats"})]),
            _completion("I've opened a search for cats."),
        ],
    )
    assert ask(brain, "look up cats") == "I've opened a search for cats."
    assert no_side_effects == ["https://www.google.com/search?q=cats"]
    tool_msg = client.requests[1]["messages"][-1]
    assert tool_msg == {
        "role": "tool", "tool_call_id": "c1", "content": "Searching Google for cats."
    }


def test_fallback_models_sent_only_when_configured(executor, registry):
    client = FakeClient([_completion("a"), _completion("b")])
    plain = OpenAIBrain(executor, registry, "m1", "sys", client=client)
    routed = OpenAIBrain(executor, registry, "m1", "sys", client=client,
                         fallback_models=("m2", "m3"))
    ask(plain, "hi")
    ask(routed, "hi")
    assert "extra_body" not in client.requests[0]
    assert client.requests[1]["extra_body"] == {"models": ["m1", "m2", "m3"]}


def test_extra_body_merges_with_model_routing(executor, registry):
    client = FakeClient([_completion("a")])
    brain = OpenAIBrain(executor, registry, "m1", "sys", client=client,
                        fallback_models=("m2",), extra_body={"reasoning_effort": "low"})
    ask(brain, "hi")
    assert client.requests[0]["extra_body"] == {"reasoning_effort": "low", "models": ["m1", "m2"]}


def test_openai_brain_stops_after_max_rounds(executor, registry):
    loop = [_completion(tool_calls=[_tool_call(f"c{i}", "get_time", {})]) for i in range(5)]
    brain, _ = make_brain(executor, registry, loop)
    assert "more steps" in ask(brain, "loop forever")


def test_openai_failure_raises_brain_error(executor, registry):
    brain, _ = make_brain(executor, registry, [RuntimeError("network down")])
    with pytest.raises(BrainError):
        ask(brain, "hi")


def test_fallback_brain_uses_rules_when_llm_fails(executor, registry):
    llm, _ = make_brain(executor, registry, [RuntimeError("network down")])
    brain = FallbackBrain(llm, RuleBasedBrain(executor))
    assert ask(brain, "what time is it").startswith("It is")


def test_failure_after_an_action_does_not_hand_over_and_repeat_it(executor, registry):
    """Groq ran a tool, then hit a rate limit: the backup must NOT redo the action."""
    from echo.brain.fallback import FallbackBrain

    calls = []
    registry.get("get_time")  # exists
    primary_client = FakeClient([
        _completion(tool_calls=[_tool_call("c1", "get_time", {})]),
        RuntimeError("429 rate limit"),                      # fails AFTER the tool ran
    ])
    primary = OpenAIBrain(executor, registry, "m", "sys", client=primary_client)

    class Backup:
        def respond(self, conv):
            calls.append("backup")
            return "backup answer"

    reply = ask(FallbackBrain(primary, Backup()), "what time is it")
    assert reply.startswith("It is") and calls == []          # answered from the tool result


@pytest.mark.parametrize(
    ("results", "spoken"),
    [(["The user did not allow lock_pc to run."], "Okay, I didn't do that."),
     (["Not done: There are 2 files called notes.txt."], "There are 2 files called notes.txt."),
     (["Error: volume failed."], "Sorry, that didn't work."),
     (["Moved 3 file(s) to the Recycle Bin: a, b and c."],
      "Moved 3 file(s) to the Recycle Bin: a, b and c.")],
)
def test_reply_from_tool_results(results, spoken):
    from echo.brain.openai_brain import reply_from_tool_results

    assert reply_from_tool_results(results) == spoken
