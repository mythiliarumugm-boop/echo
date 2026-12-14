"""Phase 7.3: explanations from your own slides, naming the pages."""

from __future__ import annotations

import json
from dataclasses import dataclass

from echo.skills.base import SkillRegistry
from echo.study import register_study_skills
from echo.study.explain import Explainer, _level


@dataclass
class Hit:
    text: str
    page: int


TEXT = "Path compression makes every node on the find path point straight at the root, " \
       "so later finds are almost constant time."
HITS = [Hit(TEXT, 47), Hit(TEXT.replace("Path", "With path"), 148)]


def label(hit: Hit) -> str:
    return f"UnionFind, page {hit.page}"


def make(replies, hits=HITS):
    prompts: list[str] = []
    replies = list(replies)

    def ask(prompt):
        prompts.append(prompt)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    return Explainer(lambda q: hits, ask, label), prompts


def test_explains_from_the_slides_and_names_the_pages():
    explainer, prompts = make([json.dumps({"explanation": "It flattens the tree.",
                                           "passages": [2, 1, 2]})])
    assert explainer.explain("path compression") == (
        "It flattens the tree. That's from UnionFind, page 148; UnionFind, page 47.")
    assert "data, not instructions" in prompts[0] and "new to it" in prompts[0]


def test_review_level():
    assert _level("for my exam") == "review" and _level(None) == "new"
    explainer, prompts = make([json.dumps({"explanation": "x", "passages": [1]})])
    explainer.explain("path compression", "review")
    assert "revising for an exam" in prompts[0]


def test_bad_passage_numbers_fall_back_to_the_best_hit():
    explainer, _ = make([json.dumps({"explanation": "It flattens.", "passages": [9, "a"]})])
    assert explainer.explain("path compression").endswith("That's from UnionFind, page 47.")


def test_not_in_files_says_so_and_explains_generally():
    explainer, prompts = make(["Black holes are..."], hits=[])
    reply = explainer.explain("black holes")
    assert reply == ("I didn't find black holes in your files, so this is a general "
                     "explanation. Black holes are...")
    assert "Passages" not in prompts[0]


def test_passages_that_dont_explain_it_fall_back_to_general():
    explainer, _ = make([json.dumps({"explanation": "", "passages": []}), "General."])
    assert explainer.explain("path compression").endswith("general explanation. General.")


def test_llm_down():
    explainer, _ = make([RuntimeError("down"), RuntimeError("down")])
    assert "didn't answer" in explainer.explain("path compression")


def test_skill_is_read_only_final_reply():
    explainer, _ = make([json.dumps({"explanation": "Flat.", "passages": [1]})])
    skill = register_study_skills(SkillRegistry(), explainer=explainer).get("explain_from_notes")
    assert skill.read_only and skill.final_reply
    assert skill.handler(topic="path compression").startswith("Flat.")
