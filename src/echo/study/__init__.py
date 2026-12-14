"""Phase 7: the study helper (quizzes from your own files; lecture notes next)."""

from __future__ import annotations

from echo.skills.base import Risk, Skill, SkillRegistry
from echo.study.quiz import Quiz


def register_study_skills(registry: SkillRegistry, quiz: Quiz,
                          default_questions: int = 5) -> SkillRegistry:
    registry.register(Skill(
        "quiz_me",
        "Quiz the user out loud on a topic from their OWN files (slides, notes, PDFs): asks "
        "questions one by one, listens, marks each answer and names the page to review. "
        "Use for 'quiz me on...', 'test me on...', 'ask me questions about...'.",
        lambda topic, questions=None: quiz.run(topic, questions or default_questions),
        {"type": "object",
         "properties": {"topic": {"type": "string",
                                  "description": "the topic or slide deck, e.g. Union-Find"},
                        "questions": {"type": ["integer", "null"],
                                      "description": "how many (only if the user says; max 10)"}},
         "required": ["topic"]},
        Risk.SAFE, final_reply=True))   # its own summary is the reply: nothing to reword
    return registry
