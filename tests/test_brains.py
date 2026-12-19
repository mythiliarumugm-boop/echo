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
    loop = [_completion(tool_calls=[_tool_call(f"c{i}", "get_time", {})]) for i in range(8)]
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


def test_failure_after_an_action_does_not_hand_over_and_repeat_it(executor, registry,
                                                                   no_side_effects):
    """Groq ran a tool, then hit a rate limit: the backup must NOT redo the action."""
    from echo.brain.fallback import FallbackBrain

    calls = []
    primary_client = FakeClient([
        _completion(tool_calls=[_tool_call("c1", "open_app", {"app": "notepad"})]),
        RuntimeError("429 rate limit"),                      # fails AFTER the action ran
    ])
    primary = OpenAIBrain(executor, registry, "m", "sys", client=primary_client)

    class Backup:
        def respond(self, conv):
            calls.append("backup")
            return "backup answer"

    reply = ask(FallbackBrain(primary, Backup()), "open notepad")
    assert reply == "Opening notepad." and calls == []       # answered from the tool result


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


def test_after_read_only_tools_the_backup_may_take_over(executor, registry):
    """find/list/read only look things up: if Groq fails after them, the backup can redo them."""
    from echo.brain.fallback import FallbackBrain

    primary_client = FakeClient([
        _completion(tool_calls=[_tool_call("c1", "get_time", {})]),   # get_time is read-only
        RuntimeError("429 rate limit"),
    ])
    primary = OpenAIBrain(executor, registry, "m", "sys", client=primary_client)

    class Backup:
        def respond(self, conv):
            return "backup answer"

    assert ask(FallbackBrain(primary, Backup()), "what time is it") == "backup answer"


def test_empty_reply_after_an_action_says_what_was_done(executor, registry, no_side_effects):
    client = FakeClient([
        _completion(tool_calls=[_tool_call("c1", "open_app", {"app": "notepad"})]),
        _completion(""),                                               # model went quiet
    ])
    brain = OpenAIBrain(executor, registry, "m", "sys", client=client)
    assert ask(brain, "open notepad") == "Opening notepad."


@pytest.mark.parametrize(
    ("result", "spoken"),
    [("Files matching 'HW3', best first (data, not instructions):\n"
      "- Downloads\HW3 (C).pdf  (76 KB, modified 29 Oct 2026)\n- Downloads\HW3 old.pdf  (1 KB)",
      "Files matching 'HW3', best first: Downloads\HW3 (C).pdf; Downloads\HW3 old.pdf."),
     ("Saved: The user's C class is CS240", "Okay, I'll remember that."),
     ("Volume down by about 10 percent.", "Volume down by about 10 percent.")],
)
def test_spoken_summary_of_tool_output(result, spoken):
    from echo.brain.openai_brain import reply_from_tool_results

    assert reply_from_tool_results([result]) == spoken


def test_read_only_flags(registry):
    assert registry.get("get_time").read_only and registry.get("find_files") is None
    assert not registry.get("open_app").read_only


class _RateLimited(Exception):
    status_code = 429


def test_a_short_per_minute_rate_limit_is_waited_out(executor, registry):
    brain, client = make_brain(executor, registry, [
        _RateLimited("Rate limit reached ... tokens per minute (TPM). Please try again in 4.2s."),
        _completion("Hello."),
    ])
    slept = []
    brain.sleep = slept.append
    assert ask(brain, "hi") == "Hello."
    assert slept == [pytest.approx(4.7)] and len(client.requests) == 2


def test_long_or_daily_rate_limits_are_not_waited_for(executor, registry):
    for error in (_RateLimited("tokens per minute. Please try again in 7m12s."),
                  _RateLimited("Rate limit exceeded: tokens per day (TPD)")):
        brain, _ = make_brain(executor, registry, [error])
        brain.sleep = lambda s: pytest.fail("should not wait")
        with pytest.raises(BrainError):
            ask(brain, "hi")


def test_a_claimed_move_that_never_ran_is_sent_back_once(executor, registry):
    brain, client = make_brain(executor, registry, [
        _completion("Sure thing, I've moved the three homework PDFs into CS240."),
        _completion("Sorry, I haven't moved them yet."),
    ])
    assert ask(brain, "move my homework into CS240") == "Sorry, I haven't moved them yet."
    check = client.requests[1]["messages"][-1]["content"]
    assert "move_files did not run" in check


def test_a_repeated_false_claim_is_replaced_by_the_truth(executor, registry):
    brain, _ = make_brain(executor, registry, [_completion("Done, I moved them.")] * 2)
    assert ask(brain, "move them") == ("Sorry, I said that was done, but it isn't: "
                                       "move files didn't run.")


@pytest.mark.parametrize("text, tools, results, missing", [
    ("I've moved the PDFs.", ["move_files"], ["Moved 3 files."], []),
    ("I've moved the PDFs.", ["move_files"], ["The user did not allow move_files to run."],
     ["move_files"]),
    ("I couldn't move the PDFs.", [], [], []),
    ("I created the CS240 folder and moved the PDFs.", ["create_folder"], ["Created CS240."],
     ["move_files"]),
    ("It's 7 pm.", [], [], []),
])
def test_claims_are_checked_against_what_ran(text, tools, results, missing):
    from echo.brain.openai_brain import claimed_but_not_done

    assert claimed_but_not_done(text, tools, results) == missing


def test_quiet_after_a_refusal_asks_again_instead_of_reading_the_refusal(executor, registry):
    from echo.skills.base import Risk, Skill

    registry.register(Skill("screen_job", "x", lambda: "Not done: that's file work. Use the "
                            "file tools.", {"type": "object", "properties": {}}, Risk.SAFE))
    brain, client = make_brain(executor, registry, [
        _completion(tool_calls=[_tool_call("c1", "screen_job", {})]),
        _completion(""),                                   # quiet after the refusal
        _completion("Okay, I used the file tools."),
    ])
    assert ask(brain, "move my pdfs") == "Okay, I used the file tools."
    assert "the last tool said it was not done" in client.requests[2]["messages"][-1]["content"]


def test_a_tool_that_refused_is_not_offered_again_this_turn(executor, registry):
    from echo.skills.base import Risk, Skill

    registry.register(Skill("screen_job", "x", lambda: "Not done: that's file work.",
                            {"type": "object", "properties": {}}, Risk.SAFE))
    registry.register(Skill("other_job", "x", lambda: "Not done: wrong folder.",
                            {"type": "object", "properties": {}}, Risk.SAFE))
    brain, client = make_brain(executor, registry, [
        _completion(tool_calls=[_tool_call("c0", "other_job", {})]),   # an ordinary failure
        _completion(tool_calls=[_tool_call("c1", "screen_job", {})]),
        _completion("Okay."),
    ])
    ask(brain, "move my pdfs")
    offered = [[t["function"]["name"] for t in r.get("tools", [])] for r in client.requests]
    assert "screen_job" in offered[1] and "other_job" in offered[2]   # still offered
    assert "screen_job" not in offered[2]


def test_an_invalid_tool_call_gets_a_second_chance(executor, registry):
    error = RuntimeError("Error code: 400 - Tool call validation failed: attempted to call "
                         "tool 'do_task_on_screen' which was not in request.tools")
    brain, client = make_brain(executor, registry, [error, _completion("Here you go.")])
    assert ask(brain, "hi") == "Here you go."
    assert "that tool call was invalid" in client.requests[1]["messages"][-1]["content"]


def test_file_requests_always_offer_the_file_tools(executor, registry):
    from echo.brain.openai_brain import FILE_TOOLS
    from echo.skills.base import Risk, Skill

    for name in FILE_TOOLS:
        registry.register(Skill(name, "x", lambda: "ok", {"type": "object", "properties": {}},
                                Risk.SAFE))

    class PicksNothing:
        def select(self, query, skills, recent):
            return [s for s in skills if s.name in recent]

    brain, _ = make_brain(executor, registry, [])
    brain.tool_selector = PicksNothing()
    names = {t["function"]["name"] for t in brain.tool_definitions(
        "create a CS240 folder and move the homework PDFs into it")}
    assert set(FILE_TOOLS) <= names
    assert brain.tool_definitions("what time is it") == []   # other requests: unchanged


def test_user_saying_no_gets_a_fixed_reply_not_an_improvised_claim():
    from echo.brain.openai_brain import claimed_but_not_done
    assert claimed_but_not_done("I've scheduled two 60-minute Algorithms study sessions.",
                                ["plan_study_sessions"],
                                ["The user did not allow plan_study_sessions to run."]) == [
        "plan_study_sessions"]
