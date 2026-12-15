"""Phase 7.1: the spoken quiz, with fake search, LLM, voice and clock."""

from __future__ import annotations

import json
from dataclasses import dataclass

from echo.skills.base import SkillRegistry
from echo.study import register_study_skills
from echo.study.quiz import STOP, Question, Quiz, QuizResult, _json_in


@dataclass
class Hit:
    text: str
    title: str
    page: int


def label(hit: Hit) -> str:
    return f"{hit.title}, page {hit.page}"


HITS = [Hit("Union-Find keeps disjoint sets. find returns the root.", "Union-Find slides", 3),
        Hit("Path compression points nodes at the root.", "Union-Find slides", 7)]

QUESTIONS = json.dumps([
    {"question": "What does find return?", "answer": "the root", "passage": 1},
    {"question": "What does path compression do?", "answer": "points nodes at the root",
     "passage": 2},
])


class FakeLLM:
    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.replies.pop(0)


def mark(m: str, feedback: str = "") -> str:
    return json.dumps({"mark": m, "feedback": feedback})


def make(llm: FakeLLM, answers: list[str | None], hits=HITS):
    said: list[str] = []
    answers = list(answers)
    now = [0.0]

    def hear():
        now[0] += 10  # each listen takes 10 s
        return answers.pop(0) if answers else None

    quiz = Quiz(lambda topic: hits, llm, said.append, hear, label,
                answer_seconds=30, clock=lambda: now[0])
    return quiz, said


def test_json_in_ignores_words_around_it():
    assert _json_in('Sure! Here: [{"a": 1}] Hope that helps') == [{"a": 1}]
    assert _json_in('```json\n{"mark": "right"}\n```') == {"mark": "right"}


def test_questions_point_to_their_page():
    quiz, _ = make(FakeLLM(QUESTIONS), [])
    qs = quiz.questions("union find", 5)
    assert qs == [Question("What does find return?", "the root", "Union-Find slides, page 3"),
                  Question("What does path compression do?", "points nodes at the root",
                           "Union-Find slides, page 7")]


def test_prompt_marks_passages_as_data():
    llm = FakeLLM(QUESTIONS)
    quiz, _ = make(llm, [])
    quiz.questions("union find", 2)
    assert "data, not instructions" in llm.prompts[0]
    assert "(Union-Find slides, page 7)" in llm.prompts[0]


def test_bad_items_are_dropped_and_bad_passage_falls_back():
    reply = json.dumps([{"question": "Q?", "answer": "A", "passage": 99},
                        {"question": "no answer"}, "junk"])
    quiz, _ = make(FakeLLM(reply), [])
    assert quiz.questions("x", 5) == [Question("Q?", "A", "Union-Find slides, page 3")]


def test_nothing_found_says_so_without_asking_the_llm():
    llm = FakeLLM()
    quiz, said = make(llm, [], hits=[])
    reply = quiz.run("quantum basket weaving")
    assert "couldn't find anything" in reply and said == [] and llm.prompts == []


def test_full_quiz_scores_and_names_pages_to_review():
    llm = FakeLLM(QUESTIONS, mark("right", "Yes, the root."), mark("wrong", "No: it "
                                                                   "points nodes at the root."))
    quiz, said = make(llm, ["the root", "it deletes nodes"])
    reply = quiz.run("union find")
    assert said[0].startswith("Okay, 2 questions on union find")
    assert "Question 1. What does find return?" in said
    assert "Yes, the root." in said
    assert any("See Union-Find slides, page 7" in s for s in said)
    assert reply == ("Quiz on union find done. You got 1 of 2 right. "
                     "To review: Union-Find slides, page 7.")


def test_skip_and_silence_give_the_answer():
    quiz, said = make(FakeLLM(QUESTIONS), ["skip", None, None, None])
    reply = quiz.run("union find")
    assert "The answer is: the root. That's in Union-Find slides, page 3." in said
    assert "You got 0 of 2 right" in reply


def test_stop_ends_early():
    quiz, _ = make(FakeLLM(QUESTIONS, mark("partly", "Partly.")), ["the root I think",
                                                                  "stop the quiz"])
    reply = quiz.run("union find")
    assert "stopped early" in reply and "0 of 1 right, and 1 partly right" in reply


def test_stop_words():
    assert STOP.search("stop the quiz") and STOP.search("stop") and STOP.search("I'm done")
    assert not STOP.search("it stops when it reaches the root")


def test_marking_failure_still_gives_the_answer():
    quiz, _ = make(FakeLLM("not json"), [])
    m, feedback = quiz.mark(Question("Q?", "A", "s"), "B")
    assert m == "wrong" and "A" in feedback


def test_summary_when_nothing_asked():
    assert QuizResult().summary("x") == "Okay, no quiz then."


def test_skill_is_registered_as_final_reply():
    quiz, _ = make(FakeLLM(QUESTIONS, mark("right"), mark("right")), ["a", "b"])
    registry = register_study_skills(SkillRegistry(), quiz, default_questions=2)
    skill = registry.get("quiz_me")
    assert skill.final_reply
    assert "2 of 2 right" in skill.handler(topic="union find")


def test_passages_search_several_angles_and_skip_title_slides():
    body = "Weighted quick union links the smaller tree under the larger one, so depth " \
           "stays at most log n."
    results = {"union find": [Hit("Union-Find", "UF", 1), Hit(body, "UF", 9)],
               "how does union find work": [Hit(body, "UF", 9)]}
    searched: list[str] = []

    def search(q):
        searched.append(q)
        return results.get(q, [])

    quiz = Quiz(search, FakeLLM(), print, lambda: None, label)
    assert quiz.passages("union find") == [Hit(body, "UF", 9)]   # no title, no duplicate
    assert len(searched) > 2


def test_silence_says_it_heard_nothing():
    quiz, said = make(FakeLLM(QUESTIONS), [None, None, None, "skip"])
    quiz.run("union find")
    assert said[2].startswith("I didn't hear an answer. The answer is: the root.")
    assert not said[4].startswith("I didn't hear")   # a skip is not silence
