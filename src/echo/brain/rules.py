"""Offline keyword brain (the v0.1 logic). Used without an API key or as a fallback."""

from __future__ import annotations

from collections.abc import Callable

from echo.core.conversation import Conversation
from echo.core.executor import ToolExecutor
from echo.skills.builtin import APPS, WEBSITES

UNKNOWN_REPLY = "I don't know how to do that yet, but I'm learning."


def third_person(fact: str) -> str:
    """'my sister is Priya' -> "The user's sister is Priya" (stored facts are about the user)."""
    out = " " + fact.strip().rstrip(".") + " "
    for a, b in ((" i am ", " the user is "), (" i'm ", " the user is "), (" i ", " the user "),
                 (" my ", " the user's "), (" me ", " the user "), (" mine ", " the user's ")):
        out = out.replace(a, b)
    out = out.strip()
    return out[0].upper() + out[1:] + "."


class RuleBasedBrain:
    service = "offline keyword mode"
    as_backup = "offline keyword mode, which only understands simple commands"

    def __init__(
        self,
        executor: ToolExecutor,
        assistant_name: str = "Echo",
        recall: Callable[[str], str | None] | None = None,
    ) -> None:
        self.executor = executor
        self.name = assistant_name
        # Offline lookup in the local knowledge index (works without internet).
        self.recall = recall

    def respond(self, conversation: Conversation) -> str:
        text = conversation.last_user_text.lower().strip()
        words = set(text.replace("?", " ").replace(",", " ").split())
        run = self.executor.execute

        can_remember = "remember_fact" in self.executor.registry
        if can_remember and text.startswith(("remember that ", "remember ")):
            fact = text.split("remember", 1)[1].strip().removeprefix("that ").strip()
            if not fact:
                return "What should I remember?"
            result = run("remember_fact", {"fact": third_person(fact)})
            if result.startswith("Refused"):
                return ("I don't store passwords or numbers like that, "
                        "but I can remember where you keep them.")
            if result.startswith("Saved"):
                return "Okay, I'll remember that."
            return "I already knew that."

        if "search" in words:
            query = text.split("search", 1)[1]
            query = query.replace("google", "").strip()
            query = query.removeprefix("for").strip()
            if not query:
                return "What should I search for?"
            return run("open_google_search", {"query": query})

        if "open" in words:
            for site in WEBSITES:
                if site in words:
                    return run("open_website", {"site": site})
            for app in APPS:
                if app in words:
                    return run("open_app", {"app": app})

        if "time" in words:
            return run("get_time")
        if "date" in words or "day" in words:
            return run("get_date")
        if "joke" in words:
            return run("tell_joke")
        if "your name" in text or "who are you" in text:
            return f"I am {self.name}, your Enhanced Computer Helping Operator."
        talked = "talk about" in text or "talked about" in text or "we discuss" in text
        if talked and "recall_conversations" in self.executor.registry:
            when = next((w for w in ("yesterday", "today") if w in words), "recent")
            recalled = run("recall_conversations", {"when": when})
            if recalled.startswith("No saved"):
                return recalled
            items = [line.split(": ", 1)[-1] for line in recalled.splitlines()[1:3]]
            return "Here's what we talked about: " + " ".join(items)
        about_me = "know about me" in text or "remember about me" in text
        if about_me and "list_facts" in self.executor.registry:
            listed = run("list_facts")
            if listed.startswith("No saved facts"):
                return "You haven't asked me to remember anything yet."
            facts = [line[2:] for line in listed.splitlines()[1:4]]
            return "Here is what you told me: " + " ".join(facts)
        if words & {"hello", "hi", "hey"}:
            return "Hello! How can I help?"

        if self.recall is not None:
            answer = self.recall(text)
            if answer:
                return answer
        return UNKNOWN_REPLY
