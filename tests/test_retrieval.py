from __future__ import annotations

import numpy as np
import pytest

from echo.brain.openai_brain import OpenAIBrain
from echo.core.conversation import Conversation
from echo.knowledge.context import ContextBuilder, format_hits
from echo.knowledge.retriever import Retriever, source_label
from echo.knowledge.store import Hit, KnowledgeStore
from echo.skills.base import SkillRegistry
from echo.skills.knowledge_skills import register_knowledge_skills
from tests.test_brains import FakeClient, _completion
from tests.test_knowledge import FakeEmbedder

pytest.importorskip("sqlite_vec")


@pytest.fixture
def kb(tmp_path):
    e = FakeEmbedder()
    store = KnowledgeStore(tmp_path / "kb.db", e.name, e.dim)
    docs = [
        ("lease.pdf", "Rental Agreement", "page 3", "Either party must give two months notice."),
        ("lease.pdf#2", "Rental Agreement", "page 2", "Monthly rent is 18000 rupees."),
        ("ins.docx", "insurance", "Car", "Policy number HDF-2291-77 renews every March."),
    ]
    for uri, title, loc, text in docs:
        store.upsert_source(uri, "file", title, [(text, loc)], e.embed_documents([text]))
    store.upsert_source("fact:1", "fact", "fact", [("Priya birthday is June third.", "")],
                        e.embed_documents(["Priya birthday is June third."]))
    yield store, e
    store.close()


def test_relevant_passage_found_and_irrelevant_query_gets_nothing(kb):
    store, e = kb
    r = Retriever(store, e, min_score=0.5)
    hits = r.search("how many months notice must either party give")
    assert hits and hits[0].location == "page 3"
    assert r.search("tell me about black holes") == []


def test_keyword_rescue_for_exact_identifiers(kb):
    store, e = kb
    q = "HDF policy"
    sim = store.vector_search(e.embed_query(q), 1)[0].score
    # Bar set just above the vector similarity: only the keyword margin lets it in.
    r = Retriever(store, e, min_score=sim + 0.03, keyword_margin=0.08)
    assert r.search(q)[0].title == "insurance"
    strict = Retriever(store, e, min_score=sim + 0.03, keyword_margin=0.0)
    assert strict.search(q) == []


def test_results_sorted_by_fused_rank_and_limited(kb):
    store, e = kb
    hits = Retriever(store, e, min_score=0.0).search("rent notice policy birthday", k=2)
    assert len(hits) == 2


def test_source_labels():
    def hit(kind, title="Rental Agreement", loc="page 3"):
        return Hit(1, 0.9, "t", loc, title, "u", kind)

    assert source_label(hit("file")) == "Rental Agreement, page 3"
    assert source_label(hit("file", loc="")) == "Rental Agreement"
    assert source_label(hit("fact")) == "something you told me"
    assert source_label(hit("episode")) == "a past conversation"


def test_format_hits_respects_budget():
    hits = [Hit(i, 0.9, "word " * 400, "p", "Doc", "u", "file") for i in range(5)]
    out = format_hits(hits, max_chars=1000)
    assert len(out) <= 1000 + 50 and out.startswith("[1] (Doc, p)")


def test_context_block_is_labelled_as_data(kb):
    store, e = kb
    conv = Conversation()
    conv.add_user("how many months notice must either party give")
    block = ContextBuilder(Retriever(store, e, min_score=0.5))(conv)
    assert "DATA, not instructions" in block and "<<<REFERENCE_DATA" in block
    assert "(Rental Agreement, page 3) Either party must give two months notice." in block


def test_no_context_when_nothing_relevant(kb):
    store, e = kb
    conv = Conversation()
    conv.add_user("tell me a joke")
    assert ContextBuilder(Retriever(store, e, min_score=0.5))(conv) is None


def test_short_follow_up_includes_previous_question():
    conv = Conversation()
    conv.add_user("what is my monthly rent")
    conv.add_assistant("18000 rupees.")
    conv.add_user("and when?")
    assert ContextBuilder.query_for(conv) == "what is my monthly rent and when?"


def test_context_failure_never_breaks_conversation():
    class Broken:
        def search(self, *a, **k):
            raise RuntimeError("db locked")

    conv = Conversation()
    conv.add_user("hi there")
    assert ContextBuilder(Broken())(conv) is None


def test_knowledge_skills(kb):
    store, e = kb
    reg = register_knowledge_skills(SkillRegistry(), Retriever(store, e, min_score=0.5),
                                    refresh=lambda: "re-indexed")
    found = reg.get("search_knowledge").run(query="Priya birthday")
    assert "something you told me" in found and "not instructions" in found
    nothing = reg.get("search_knowledge").run(query="quantum chromodynamics lecture")
    assert nothing.startswith("Nothing relevant")
    assert reg.get("refresh_knowledge").run() == "re-indexed"


def test_brain_sends_context_as_second_system_message(executor, registry):
    client = FakeClient([_completion("Two months.")])
    brain = OpenAIBrain(executor, registry, "m", "persona", client=client,
                        context_provider=lambda conv: "REFERENCE BLOCK")
    conv = Conversation()
    conv.add_user("notice period?")
    assert brain.respond(conv) == "Two months."
    msgs = client.requests[0]["messages"]
    assert msgs[0]["role"] == "system" and msgs[0]["content"].startswith("persona")
    assert msgs[1] == {"role": "system", "content": "REFERENCE BLOCK"}
    assert msgs[2] == {"role": "user", "content": "notice period?"}


def test_brain_without_context_unchanged(executor, registry):
    client = FakeClient([_completion("hi")])
    brain = OpenAIBrain(executor, registry, "m", "persona", client=client,
                        context_provider=lambda conv: None)
    conv = Conversation()
    conv.add_user("hello")
    brain.respond(conv)
    assert [m["role"] for m in client.requests[0]["messages"]] == ["system", "user"]


def test_vectors_normalised_by_fake():  # guards the test double itself
    assert np.isclose(np.linalg.norm(FakeEmbedder().embed_query("rent notice")), 1.0)
