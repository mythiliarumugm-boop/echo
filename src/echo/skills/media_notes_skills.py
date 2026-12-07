"""Phase 4.2: open any installed app, play music on Spotify / YouTube, quick notes."""

from __future__ import annotations

import datetime as dt
import os
import webbrowser
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote, quote_plus

from echo.skills.base import Skill, SkillRegistry
from echo.system.apps import AppFinder, launch_target


def _schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required}


def register_media_notes_skills(
    registry: SkillRegistry,
    finder: AppFinder | None,
    notes_folder: Path | None,
    launcher: Callable[[str], None] | None = None,
    browser: Callable[[str], object] | None = None,
) -> SkillRegistry:
    launch = launcher or (lambda target: os.startfile(target))  # type: ignore[attr-defined]
    open_url = browser or webbrowser.open

    # -- any installed app ---------------------------------------------------------------
    if finder is not None:
        def open_installed_app(name: str) -> str:
            app = finder.find(name)
            if app is None:
                some = ", ".join(finder.names(12))
                return f"I couldn't find an app called {name}. Some I can open: {some}."
            launch(launch_target(app))
            return f"Opening {app.name}."

        registry.register(Skill(
            "open_installed_app",
            "Open ANY app installed on this PC by name (from the Start menu), e.g. WhatsApp, "
            "Outlook, Telegram, Zoom. Use open_app first for common ones; use this for the rest.",
            open_installed_app,
            _schema({"name": {"type": "string", "description": "the app's name"}}, ["name"])))

    # -- music ---------------------------------------------------------------------------
    def play_music(query: str, service: str | None = None) -> str:
        service = (service or "spotify").lower().replace(" ", "")
        query = query.strip()
        if not query:
            return "What should I play?"
        if service == "spotify":
            launch(f"spotify:search:{quote(query)}")
            return (f"Opened Spotify searching for {query}. Say 'play' or 'next' to control it.")
        if service in ("youtubemusic", "ytmusic"):
            open_url(f"https://music.youtube.com/search?q={quote_plus(query)}")
            return f"Opened YouTube Music for {query}."
        if service == "youtube":
            open_url(f"https://www.youtube.com/results?search_query={quote_plus(query)}")
            return f"Opened YouTube for {query}."
        return "I can play music on Spotify, YouTube or YouTube Music."

    registry.register(Skill(
        "play_music",
        "Find a song, artist, album or playlist on Spotify (default), YouTube or YouTube Music "
        "and open it. Echo cannot download music.",
        play_music,
        _schema({"query": {"type": "string", "description": "what to play"},
                 "service": {"type": ["string", "null"],
                             "enum": ["spotify", "youtube", "youtube music", None]}},
                ["query"])))

    # -- quick notes ---------------------------------------------------------------------
    if notes_folder is not None:
        def note_file() -> Path:
            return notes_folder / f"Notes {dt.date.today():%Y-%m}.md"

        def take_note(text: str) -> str:
            text = " ".join(text.split())
            if not text:
                return "What should the note say?"
            notes_folder.mkdir(parents=True, exist_ok=True)
            stamp = dt.datetime.now().strftime("%A %d %B %Y, %I:%M %p")
            path = note_file()
            with path.open("a", encoding="utf-8") as f:
                if f.tell() == 0:
                    f.write(f"# Echo notes - {dt.date.today():%B %Y}\n")
                f.write(f"\n## {stamp}\n{text}\n")
            return f"Noted, in {path.name}."

        def read_notes(count: int | None = None) -> str:
            files = sorted(notes_folder.glob("Notes *.md")) if notes_folder.is_dir() else []
            entries: list[str] = []
            for path in reversed(files):
                blocks = path.read_text(encoding="utf-8").split("\n## ")[1:]
                entries.extend(reversed(blocks))
                if len(entries) >= (count or 5):
                    break
            if not entries:
                return "You don't have any notes yet."
            shown = [b.replace("\n", ": ", 1).strip() for b in entries[: count or 5]]
            return "Your latest notes (newest first):\n" + "\n".join(f"- {s}" for s in shown)

        registry.register(Skill(
            "take_note",
            "Save a quick note the user dictates (\"take a note: ...\", \"note that ...\"). "
            "Notes are kept in Documents\\Echo Notes and Echo can answer from them later.",
            take_note, _schema({"text": {"type": "string"}}, ["text"])))
        registry.register(Skill(
            "read_notes", "Read back the user's most recent quick notes.",
            read_notes,
            _schema({"count": {"type": ["integer", "null"], "description": "how many"}}, []),
            read_only=True))
    return registry
