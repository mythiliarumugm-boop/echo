from __future__ import annotations

import pytest

from echo.brain.rules import RuleBasedBrain, third_person
from echo.core.conversation import Conversation
from echo.core.executor import ToolExecutor
from echo.core.safety import PermissionPolicy
from echo.knowledge.memory import FactMemory, looks_secret
from echo.knowledge.retriever import Retriever
from echo.knowledge.store import KnowledgeStore
from echo.skills.base import SkillRegistry
from echo.skills.builtin import register_builtin_skills
from echo.skills.knowledge_skills import register_knowledge_skills, scope_note
from tests.test_knowledge import FakeEmbedder

pytest.importorskip("sqlite_vec")


@pytest.fixture
def memory(tmp_path):
    e = FakeEmbedder()
    store = KnowledgeStore(tmp_path / "kb.db", e.name, e.dim)
    yield FactMemory(store, e)
    store.close()


def skills(memory: FactMemory, confirm=None):
    reg = register_knowledge_skills(
        register_builtin_skills(SkillRegistry()),
        Retriever(memory.store, memory.embedder, min_score=0.3),
        facts=memory,
        folder=None,
    )
    return reg, ToolExecutor(reg, PermissionPolicy(confirm))


def test_remember_list_and_recall(memory):
    assert memory.remember("The user's sister Priya's birthday is on 3 June.").startswith("Saved")
    assert memory.remember("The user's car is a blue Honda City.").startswith("Saved")
    assert [f.text for f in memory.all()] == ["The user's car is a blue Honda City.",
                                             "The user's sister Priya's birthday is on 3 June."]
    hits = Retriever(memory.store, memory.embedder, min_score=0.3).search("Priya birthday")
    assert hits[0].kind == "fact" and "3 June" in hits[0].text


def test_duplicates_not_saved_twice(memory):
    memory.remember("The user's car is a blue Honda City.")
    assert memory.remember("The user's car is a blue Honda City").startswith("Already remembered")
    assert len(memory.all()) == 1


def test_facts_persist_across_sessions(tmp_path):
    e = FakeEmbedder()
    s1 = KnowledgeStore(tmp_path / "kb.db", e.name, e.dim)
    FactMemory(s1, e).remember("The user's blood group is B positive.")
    s1.close()
    s2 = KnowledgeStore(tmp_path / "kb.db", e.name, e.dim)   # a new session
    assert [f.text for f in FactMemory(s2, e).all()] == ["The user's blood group is B positive."]
    s2.close()


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("The user's bank password is hunter2.", True),
        ("The user's ATM PIN is 4321.", True),
        ("The user's credit card number is 4111 1111.", True),
        ("The user's wifi password is written in the blue notebook.", False),  # location only
        ("The user's sister lives in Chennai.", False),
    ],
)
def test_secret_detection(text, secret):
    assert looks_secret(text) is secret


def test_secrets_are_refused(memory):
    assert memory.remember("The user's bank password is hunter2.").startswith("Refused")
    assert memory.all() == []


def test_forget_requires_confirmation_naming_the_fact(memory):
    memory.remember("The user's gym membership ends in August.")
    questions = []
    _, executor = skills(memory, confirm=lambda q: questions.append(q) or False)
    executor.execute("forget_fact", {"query": "gym membership"})
    assert questions == ["Should I forget that your gym membership ends in August?"]
    assert len(memory.all()) == 1                           # said no: kept

    _, executor = skills(memory, confirm=lambda q: True)
    assert executor.execute("forget_fact", {"query": "gym membership"}).startswith("Forgotten")
    assert memory.all() == []


def test_forget_matches_unrelated_query_to_nothing(memory):
    memory.remember("The user's gym membership ends in August.")
    assert memory.best_match("quantum physics lecture") is None
    assert memory.forget("quantum physics lecture").startswith("No saved fact")
    assert len(memory.all()) == 1


def test_forget_without_confirmer_is_refused(memory):
    memory.remember("The user's gym membership ends in August.")
    _, executor = skills(memory, confirm=None)
    assert "did not allow" in executor.execute("forget_fact", {"query": "gym"})
    assert len(memory.all()) == 1


def test_list_facts_skill(memory):
    _, executor = skills(memory)
    assert executor.execute("list_facts") == "No saved facts yet."
    executor.execute("remember_fact", {"fact": "The user likes filter coffee."})
    assert "- The user likes filter coffee." in executor.execute("list_facts")


def test_search_empty_knowledge_explains_scope(memory):
    _, executor = skills(memory)
    out = executor.execute("search_knowledge", {"query": "what is in my C drive"})
    assert "EMPTY" in out and "cannot browse" in out


def test_scope_note_with_files():
    note = scope_note(None, 12)
    assert "12 document(s)" in note and "cannot browse" in note


@pytest.mark.parametrize(
    ("said", "stored"),
    [
        ("my sister priya's birthday is on 3 june",
         "The user's sister priya's birthday is on 3 june."),
        ("i am allergic to penicillin", "The user is allergic to penicillin."),
        ("the spare key is under the mat", "The spare key is under the mat."),
    ],
)
def test_third_person(said, stored):
    assert third_person(said) == stored


def test_rules_brain_remember_offline(memory):
    reg, executor = skills(memory)
    brain = RuleBasedBrain(executor)
    conv = Conversation()
    conv.add_user("Remember that my locker number is 42")
    assert brain.respond(conv) == "Okay, I'll remember that."
    assert memory.all()[0].text == "The user's locker number is 42."
    conv.add_user("remember my bank password is hunter2")
    assert brain.respond(conv).startswith("I don't store passwords")


def test_offline_brain_answers_from_local_knowledge(memory):
    from echo.app import offline_recall
    from echo.knowledge.context import ContextBuilder

    memory.remember("The user parks the car on level B2 at the office.")
    memory.remember("The user's sister Priya's birthday is on 3 June.")
    reg, executor = skills(memory)
    retriever = Retriever(memory.store, memory.embedder, min_score=0.3)
    brain = RuleBasedBrain(executor, recall=offline_recall(ContextBuilder(retriever)))

    def ask(q):
        conv = Conversation()
        conv.add_user(q)
        return brain.respond(conv)

    assert ask("where does the user park the car") == (
        "You told me: you park the car on level B2 at the office.")
    assert ask("what do you know about me").startswith("Here is what you told me: ")
    assert ask("teleport me to mars") == "I don't know how to do that yet, but I'm learning."


@pytest.mark.parametrize(
    ("stored", "spoken"),
    [
        ("The user's sister is Priya.", "your sister is Priya."),
        ("The user is allergic to penicillin.", "you are allergic to penicillin."),
        ("The user has a blue Honda City.", "you have a blue Honda City."),
        ("The user parks on level B2.", "you park on level B2."),
        ("The user studies at night.", "you study at night."),
        ("The user watches cricket.", "you watch cricket."),
        ("The spare key is under the mat.", "The spare key is under the mat."),
    ],
)
def test_second_person(stored, spoken):
    from echo.knowledge.memory import second_person

    assert second_person(stored) == spoken


def test_rules_brain_without_memory_ignores_remember(executor):
    conv = Conversation()
    conv.add_user("remember that my locker number is 42")
    assert "learning" in RuleBasedBrain(executor).respond(conv)  # falls through to unknown
