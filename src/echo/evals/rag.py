"""Own-files RAG evaluation: does Echo answer questions about YOUR documents correctly?

    python -m echo.evals.rag            # uses data/eval/rag_questions.json

Each question names its source document and the facts a correct answer must contain:
    [{"q": "...", "source": "HW1 (C)", "any": ["4", "four"], "all": []}, ...]
A question passes when the answer contains one of `any` (if given) and all of `all`.
Retrieval is scored separately: was the source among the passages Echo looked at?
The questions file lives in data/eval/ (git-ignored): it is about your own documents.
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from echo.config import PROJECT_ROOT

QUESTIONS = PROJECT_ROOT / "data" / "eval" / "rag_questions.json"


def answer_ok(answer: str, any_of: list[str], all_of: list[str]) -> bool:
    # str.split() also splits on non-breaking and narrow spaces the model sometimes uses
    text = " ".join(answer.lower().replace("’", "'").split())
    has_any = not any_of or any(term.lower() in text for term in any_of)
    return has_any and all(term.lower() in text for term in all_of)


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python -m echo.evals.rag")
    parser.add_argument("--questions", default=str(QUESTIONS))
    parser.add_argument("--pace", type=float, default=10.0,
                        help="seconds between questions (Groq free tier: 8k tokens/min)")
    args = parser.parse_args(argv)

    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env")
    from echo.app import build_brain, build_files, build_knowledge
    from echo.config import load_settings
    from echo.core.conversation import Conversation
    from echo.core.executor import ToolExecutor
    from echo.core.safety import PermissionPolicy
    from echo.skills.base import SkillRegistry
    from echo.skills.builtin import register_builtin_skills

    settings = load_settings()
    settings = settings.__class__(**{**settings.__dict__, "files": settings.files.__class__(
        **{**settings.files.__dict__, "index_on_start": False})})  # don't index during the eval
    registry = register_builtin_skills(SkillRegistry())
    access = build_files(settings, registry)
    context = build_knowledge(settings, registry, access)
    # No confirmer: anything risky is refused, so the eval can never change your files.
    brain = build_brain(settings, ToolExecutor(registry, PermissionPolicy(None)), registry,
                        None, context)
    questions = json.loads(open(args.questions, encoding="utf-8").read())

    retrieved = answered = 0
    rows = []
    for i, item in enumerate(questions, 1):
        hits = context.retriever.search(item["q"], k=4) if context else []
        found = any(item["source"].lower() in h.uri.lower() for h in hits)
        conv = Conversation()
        conv.add_user(item["q"])
        try:
            reply = brain.respond(conv)
        except Exception as exc:  # count it and go on
            reply = f"(error: {exc})"
        ok = answer_ok(reply, item.get("any", []), item.get("all", []))
        retrieved += found
        answered += ok
        rows.append({**item, "retrieved": found, "correct": ok, "answer": reply})
        print(f"{i:2d}. {'PASS' if ok else 'FAIL'} retrieval={'yes' if found else 'no '} "
              f"{item['q']}\n      -> {' '.join(reply.split())[:150]}", flush=True)
        if i < len(questions):
            time.sleep(args.pace)

    n = len(questions)
    print(f"\nAnswers correct: {answered}/{n}   Right document retrieved: {retrieved}/{n}")
    out = QUESTIONS.parent / f"rag-results-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Details saved to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
