"""`do_task_on_screen`: the one skill the main conversation sees for screen work.

The screen-control skills themselves (look, click, type...) are only offered inside a
task, where the agent loop's rules apply: stop, budgets, waiting for the user, and
acting only in the task's own windows.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from echo.agent.control import StopListener, TaskControl
from echo.agent.loop import AgentLoop
from echo.agent.skills import AgentSession
from echo.skills.base import Risk, Skill, SkillRegistry

log = logging.getLogger(__name__)

DESCRIPTION = (
    "Carry out a multi-step task in desktop apps by looking at the screen, clicking and "
    "typing, e.g. 'open Notepad, write a shopping list and save it as list.txt' or 'in "
    "File Explorer, make a folder called CS240 in Documents'. Use it only when the user "
    "asks you to DO something in an app that no other tool can do. Pass the user's task "
    "in their own words, with every detail they gave.")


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
        self.control.begin()
        try:
            self.session.begin_task()
            self.say(f"Okay, I'm on it.{self.stop_hint}")
            if self.listener is not None:
                self.listener.start()
            log.info("task started: %s", task)
            report = self.loop.run(task)
            log.info("task ended: %s", report)
            return report
        finally:
            self.control.end()
            if self.listener is not None:
                self.listener.join()
            self.session.end_task()


def register_task_skill(registry: SkillRegistry, tasks: ScreenTasks) -> SkillRegistry:
    registry.register(Skill(
        "do_task_on_screen", DESCRIPTION, tasks.run,
        {"type": "object",
         "properties": {"task": {"type": "string", "description": "the task, in full"}},
         "required": ["task"]},
        Risk.SAFE))  # each step inside is checked on its own
    return registry
