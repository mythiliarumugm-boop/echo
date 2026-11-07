from __future__ import annotations

import datetime as dt
import time

import pytest

from echo.brain.rules import RuleBasedBrain
from echo.core.conversation import Conversation
from echo.core.executor import ToolExecutor
from echo.core.orchestrator import Assistant
from echo.core.safety import PermissionPolicy
from echo.knowledge.episodes import EpisodeMemory, date_range, describe_when, extractive_summary
from echo.knowledge.retriever import Retriever
from echo.knowledge.store import KnowledgeStore
from echo.skills.base import SkillRegistry
from echo.skills.builtin import register_builtin_skills
from echo.skills.knowledge_skills import register_knowledge_skills
from tests.conftest import RecordingOutput, ScriptedInput
from tests.test_knowledge import FakeEmbedder

pytest.importorskip("sqlite_vec")


@pytest.fixture
def store(tmp_path):
    e = FakeEmbedder()
    s = KnowledgeStore(tmp_path / "kb.db", e.name, e.dim)
    yield s
    s.close()


def memory(store, summariser=None, min_user_turns=2):
    return EpisodeMemory(store, FakeEmbedder(), summariser, min_user_turns)


def converse(ep, *pairs):
    ep.start()
    for user, reply in pairs:
        ep.add_turn("user", user)
        ep.add_turn("assistant", reply)


def test_session_summarised_and_indexed_as_episode(store):
    seen = {}

    def summariser(transcript):
        seen["t"] = transcript
        return "The user planned a trip to Goa in December and asked about flights."

    ep = memory(store, summariser)
    converse(ep, ("I want to go to Goa in December", "Nice!"),
             ("how much are flights", "Around 6000 rupees."))
    episode = ep.end()
    assert episode.turns == 2 and "Goa" in episode.summary
    assert "User: I want to go to Goa in December\nEcho: Nice!" in seen["t"]
    hit = Retriever(store, FakeEmbedder(), min_score=0.3).search("trip to Goa flights")[0]
    assert hit.kind == "episode" and hit.text.startswith("Conversation on ")


def test_short_sessions_are_not_kept(store):
    ep = memory(store, lambda t: "x", min_user_turns=2)
    converse(ep, ("what time is it", "It is 5 PM."))
    assert ep.end() is None
    assert store.db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    assert store.stats()["episodes"] == 0


def test_offline_fallback_summary_when_llm_fails(store):
    def broken(_):
        raise RuntimeError("rate limited")

    ep = memory(store, broken)
    converse(ep, ("explain recursion", "..."), ("and give an example", "..."))
    assert ep.end().summary == "The user asked about: explain recursion; and give an example."


def test_extractive_summary_skips_secrets():
    turns = [("user", "my bank password is hunter2"), ("user", "what is a linked list")]
    assert extractive_summary(turns) == "The user asked about: what is a linked list."


def test_crashed_session_summarised_at_next_startup(store):
    ep = memory(store, None)  # session never ended (crash)
    converse(ep, ("help me revise limits", "Sure."), ("what is L'Hopital's rule", "..."))
    ep2 = memory(store, lambda t: "The user revised calculus limits.")  # next startup
    assert ep2.summarise_pending() == 1
    assert store.stats()["episodes"] == 1


def test_date_ranges():
    now = dt.datetime(2026, 11, 6, 21, 0)  # a Friday evening
    s, e, label = date_range("yesterday", now)
    assert dt.datetime.fromtimestamp(s) == dt.datetime(2026, 11, 5)
    assert dt.datetime.fromtimestamp(e) == dt.datetime(2026, 11, 6) and label == "yesterday"
    s, _, _ = date_range("this week", now)
    assert dt.datetime.fromtimestamp(s) == dt.datetime(2026, 11, 2)  # Monday
    assert date_range("2026-10-31", now)[2] == "on 31 October 2026"
    assert date_range("the day after the meeting", now) is None


def test_describe_when():
    ts = dt.datetime(2026, 11, 6, 20, 15).timestamp()
    assert describe_when(ts) == "Friday 6 November 2026, evening"


def test_recall_by_date(store):
    ep = memory(store, lambda t: "The user asked for help with the percolation assignment.")
    converse(ep, ("help with percolation", "..."), ("what is union find", "..."))
    ep.end()
    yesterday = time.time() - 86400
    store.db.execute("UPDATE sessions SET started = ?", (yesterday,))
    store.db.commit()
    assert "percolation" in ep.recall("yesterday")
    assert ep.recall("today") == "No saved conversations today."
    assert "can't work out" in ep.recall("someday")


def test_assistant_records_turns_and_closes_session_on_goodbye(store):
    ep = memory(store, lambda t: "The user asked the time twice.")
    reg = register_builtin_skills(SkillRegistry())
    brain = RuleBasedBrain(ToolExecutor(reg, PermissionPolicy()))
    Assistant("Echo", ScriptedInput(["what time is it", "what time is it now", "bye"]),
              RecordingOutput(), brain, Conversation(), episodes=ep).run()
    assert store.stats()["episodes"] == 1
    (summary,) = store.db.execute("SELECT summary FROM sessions").fetchone()
    assert summary == "The user asked the time twice."


def test_session_saved_even_on_ctrl_c(store):
    ep = memory(store, lambda t: "The user asked two questions.")
    reg = register_builtin_skills(SkillRegistry())
    brain = RuleBasedBrain(ToolExecutor(reg, PermissionPolicy()))
    Assistant("Echo", ScriptedInput(["hello", "what time is it"]),  # then Ctrl+C
              RecordingOutput(), brain, Conversation(), episodes=ep).run()
    assert store.stats()["episodes"] == 1


def test_recall_skill_and_offline_brain(store):
    ep = memory(store, lambda t: "The user talked about the Mozart waltz assignment.")
    converse(ep, ("mozart waltz", "..."), ("how do dice map to bars", "..."))
    ep.end()
    reg = register_knowledge_skills(register_builtin_skills(SkillRegistry()),
                                    Retriever(store, FakeEmbedder(), 0.3), episodes=ep)
    executor = ToolExecutor(reg, PermissionPolicy())
    assert "Mozart" in executor.execute("recall_conversations", {"when": "today"})
    conv = Conversation()
    conv.add_user("what did we talk about today")
    assert "Mozart waltz" in RuleBasedBrain(executor).respond(conv)
