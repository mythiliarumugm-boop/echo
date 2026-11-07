"""Offline keyword brain (the v0.1 logic). Used without an API key or as a fallback."""

from __future__ import annotations

from echo.core.conversation import Conversation
from echo.core.executor import ToolExecutor
from echo.skills.builtin import APPS, WEBSITES

UNKNOWN_REPLY = "I don't know how to do that yet, but I'm learning."


class RuleBasedBrain:
    service = "offline keyword mode"
    as_backup = "offline keyword mode, which only understands simple commands"
    def __init__(self, executor: ToolExecutor, assistant_name: str = "Echo") -> None:
        self.executor = executor
        self.name = assistant_name

    def respond(self, conversation: Conversation) -> str:
        text = conversation.last_user_text.lower().strip()
        words = set(text.replace("?", " ").replace(",", " ").split())
        run = self.executor.execute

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
        if words & {"hello", "hi", "hey"}:
            return "Hello! How can I help?"

        return UNKNOWN_REPLY
