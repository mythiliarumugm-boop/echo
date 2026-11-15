"""The starter skill set, ported from the v0.1 prototype."""

from __future__ import annotations

import datetime
import os
import random
import webbrowser
from urllib.parse import quote_plus

from echo.skills.base import Risk, Skill, SkillRegistry
from echo.system.windows import APPS as _SYSTEM_APPS
from echo.system.windows import app_key

JOKES = [
    "Why do programmers prefer dark mode? Because light attracts bugs.",
    "I told my computer I needed a break. It said: no problem, I'll go to sleep.",
    "Why did the Python programmer wear glasses? Because they couldn't C.",
]

# Only these sites/apps can be opened. Unknown names are refused rather than guessed,
# which matters once an LLM (not a keyword list) is choosing the arguments.
WEBSITES = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
}
# App name -> what to launch. The full table (with process names for closing and window
# titles for switching) lives in echo.system.windows.
APPS = {name: target for name, (target, _image, _title) in _SYSTEM_APPS.items()}


def get_time() -> str:
    return f"It is {datetime.datetime.now().strftime('%I:%M %p').lstrip('0')}."


def get_date() -> str:
    return f"Today is {datetime.datetime.now().strftime('%A, %B %d, %Y')}."


def tell_joke() -> str:
    return random.choice(JOKES)


def open_google_search(query: str) -> str:
    query = query.strip()
    if not query:
        return "Nothing to search for."
    webbrowser.open(f"https://www.google.com/search?q={quote_plus(query)}")
    return f"Searching Google for {query}."


def open_website(site: str) -> str:
    url = WEBSITES.get(site.strip().lower())
    if url is None:
        return f"I can't open {site}. I know: {', '.join(WEBSITES)}."
    webbrowser.open(url)
    return f"Opening {site}."


def open_app(app: str) -> str:
    key = app_key(app)
    if key is None:
        return f"I can't open {app}. I know: {', '.join(APPS)}."
    try:
        os.startfile(APPS[key])  # type: ignore[attr-defined]  # Windows-only
    except OSError:
        return f"{key.title()} doesn't seem to be installed on this PC."
    return f"Opening {key}."


def register_builtin_skills(registry: SkillRegistry) -> SkillRegistry:
    def one_string(name: str, description: str, enum: list[str] | None = None) -> dict:
        prop: dict = {"type": "string", "description": description}
        if enum:
            prop["enum"] = enum
        return {"type": "object", "properties": {name: prop}, "required": [name]}

    for skill in (
        Skill("get_time", "Tell the current local time.", get_time),
        Skill("get_date", "Tell today's date.", get_date),
        Skill("tell_joke", "Tell a short programming joke.", tell_joke),
        Skill(
            "open_google_search",
            "Open a Google results page in the user's web browser for them to read. "
            "This returns NO information to you. Use it ONLY when the user explicitly "
            "asks to search Google, search the web, or look something up in the browser. "
            "Never use it to answer a question yourself.",
            open_google_search,
            one_string("query", "What to search for."),
        ),
        Skill(
            "open_website",
            "Open a well-known website in the browser.",
            open_website,
            one_string("site", "Which site to open.", list(WEBSITES)),
        ),
        Skill(
            "open_app",
            "Open a desktop application.",
            open_app,
            one_string("app", "Which app to open.", list(APPS)),
            risk=Risk.SAFE,
        ),
    ):
        registry.register(skill)
    return registry
