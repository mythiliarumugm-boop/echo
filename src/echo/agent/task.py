"""`do_task_on_screen`: the one skill the main conversation sees for screen work.

The screen-control skills themselves (look, click, type...) are only offered inside a
task, where the agent loop's rules apply: stop, budgets, waiting for the user, and
acting only in the task's own windows.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable

from echo.agent.control import StopListener, TaskControl
from echo.agent.loop import AgentLoop
from echo.agent.skills import AgentSession
from echo.skills.base import Risk, Skill, SkillRegistry
from echo.ui.orb import OrbState
from echo.ui.presence import presence

log = logging.getLogger(__name__)

DESCRIPTION = (
    "Carry out a multi-step task in desktop apps by looking at the screen, clicking and "
    "typing, e.g. 'open Notepad, write a shopping list and save it as list.txt' or 'in "
    "Chrome, search for union-find and copy the first link'. Use it only when the user "
    "asks you to DO something in an app that no other tool can do. NEVER use it for files "
    "or folders (find, create, move, delete): use the file tools. Pass the user's task "
    "in their own words, with every detail they gave.")


# Moving, copying, renaming or deleting files and making folders is done with the file
# tools (exact names, read back, Recycle Bin), never by clicking around File Explorer.
FILE_WORK = re.compile(r"(?i)\b(?:move|copy|rename|delete|remove|organi[sz]e|sort|drag|"
                       r"transfer|put)\b.{0,80}"
                       r"\b(?:files?|folders?|subfolders?|pdfs?|documents?|photos?|downloads)\b"
                       r"|\b(?:create|make|new)\b.{0,20}\bfolders?\b"
                       r"|\bfile explorer\b|\bwindows explorer\b")
APP_WORK = re.compile(r"(?i)\b(?:notepad|word|excel|powerpoint|chrome|edge|browser|outlook|"
                      r"spotify|teams|settings|web ?page|website)\b")


class ScreenTasks:
    def __init__(self, loop: AgentLoop, session: AgentSession, control: TaskControl,
                 listener: StopListener | None = None,
                 say: Callable[[str], None] | None = None, stop_hint: str = "") -> None:
        self.loop = loop
        self.session = session
        self.control = control
        self.listener = listener
        self.say = say or (lambda text: None)
        self.stop_hint = stop_hint

    def run(self, task: str) -> str:
        task = " ".join(str(task).split())
        if not task:
            return "What should I do on the screen?"
        if self.control.running:
            return "Not done: I'm already working on a task."
        if FILE_WORK.search(task) and not APP_WORK.search(task):
            return ("Not done: that's file work. Use the file tools instead: find_files or "
                    "list_folder, create_folder, move_files, rename_file, delete_files.")
        self.control.begin()
        try:
            self.session.begin_task()
            self.say(f"Okay, I'm on it.{self.stop_hint}")
            if self.listener is not None:
                self.listener.start()
            log.info("task started: %s", task)
            with presence().busy(OrbState.WORKING):  # the orb moves to a corner
                report = self.loop.run(task)
            log.info("task ended: %s", report)
            return report
        finally:
            self.control.end()
            if self.listener is not None:
                self.listener.join()
            self.session.end_task()


def spoken(report: str) -> str:
    """'Task not finished (3 steps): X. Done before that: ...' -> what Echo says."""
    head, _, text = report.partition("): ")
    if not text:
        return report
    if head.startswith("Task finished"):
        return text
    done = ""
    if " Done before that: " in text:
        text, _, done = text.partition(" Done before that: ")
        done = f" What I did do: {done}"
    return f"I didn't finish that. {text}{done}"


def register_task_skill(registry: SkillRegistry, tasks: ScreenTasks) -> SkillRegistry:
    registry.register(Skill(
        "do_task_on_screen", DESCRIPTION, lambda task: spoken(tasks.run(task)),
        {"type": "object",
         "properties": {"task": {"type": "string", "description": "the task, in full"}},
         "required": ["task"]},
        Risk.SAFE, final_reply=True))  # each step inside is checked on its own
    return registry
