"""Phase 7: the study helper: quizzes and explanations from your own files, notes from
a lecture."""

from __future__ import annotations

from typing import TYPE_CHECKING

from echo.skills.base import Risk, Skill, SkillRegistry

if TYPE_CHECKING:
    from echo.study.explain import Explainer
    from echo.study.lecture import LectureNotes
    from echo.study.plan import StudyPlanner
    from echo.study.quiz import Quiz

LECTURE_QUESTION = ("I'll listen to this class and keep only the notes, no audio. Does your "
                    "instructor allow recording?")


def register_study_skills(registry: SkillRegistry, quiz: Quiz | None = None,
                          default_questions: int = 5,
                          lecture: LectureNotes | None = None,
                          explainer: Explainer | None = None,
                          planner: StudyPlanner | None = None) -> SkillRegistry:
    if quiz is not None:
        registry.register(Skill(
            "quiz_me",
            "Quiz the user out loud on a topic from their OWN files (slides, notes, PDFs): "
            "asks questions one by one, listens, marks each answer and names the page to "
            "review. Use for 'quiz me on...', 'test me on...', 'ask me questions about...'.",
            lambda topic, questions=None: quiz.run(topic, questions or default_questions),
            {"type": "object",
             "properties": {"topic": {"type": "string",
                                      "description": "the topic or slide deck, e.g. Union-Find"},
                            "questions": {"type": ["integer", "null"],
                                          "description": "how many (only if the user says; "
                                                         "max 10)"}},
             "required": ["topic"]},
            Risk.SAFE, final_reply=True))   # its own summary is the reply: nothing to reword
    if explainer is not None:
        registry.register(Skill(
            "explain_from_notes",
            "Explain a topic the user is studying, from their OWN slides and notes, out loud, "
            "naming the pages used. Use for 'explain X like I'm new to it', 'explain X from my "
            "slides/notes', or a course topic they are revising. Not for general questions "
            "unrelated to their classes.",
            lambda topic, level=None: explainer.explain(topic, level),
            {"type": "object",
             "properties": {"topic": {"type": "string", "description": "e.g. path compression"},
                            "level": {"type": ["string", "null"],
                                      "description": "'new' (default) or 'review' for exam "
                                                     "revision"}},
             "required": ["topic"]},
            Risk.SAFE, read_only=True, final_reply=True))
    if lecture is not None:
        registry.register(Skill(
            "take_lecture_notes",
            "Listen to a whole class, lecture or talk and write study notes from it (key "
            "points, definitions, to-dos) until the user says 'Echo, stop taking notes'. Use "
            "for 'take notes for this class', 'record this lecture'. NOT for a quick one-line "
            "note: that is take_note.",
            lambda course=None: lecture.run(course),
            {"type": "object",
             "properties": {"course": {"type": ["string", "null"],
                                       "description": "the class name if the user said it, "
                                                      "e.g. CS240"}}},
            Risk.CONFIRM,
            confirm_question=lambda args: LECTURE_QUESTION,  # record only where allowed
            final_reply=True))
    if planner is not None:
        registry.register(Skill(
            "plan_study_sessions",
            "Plan study sessions before an exam or deadline: finds free times in the user's "
            "calendar, spread over the days before, reads them back and adds them after a "
            "yes. Use for 'plan 3 study sessions before Friday's exam'.",
            planner.add,
            {"type": "object",
             "properties": {"subject": {"type": "string", "description": "e.g. Algorithms"},
                            "before": {"type": "string",
                                       "description": "the exam or deadline date, YYYY-MM-DD"},
                            "sessions": {"type": ["integer", "null"],
                                         "description": "how many (default 3)"},
                            "minutes": {"type": ["integer", "null"],
                                        "description": "each session (default 60)"}},
             "required": ["subject", "before"]},
            Risk.CONFIRM, confirm_question=planner.question, risk_for=planner.risk_for,
            final_reply=True))
    return registry
