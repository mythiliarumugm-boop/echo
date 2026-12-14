"""Phase 5.3: the agent loop - stop, budgets, waiting for the user, only its own windows."""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from echo.agent.actions import FocusLost, Stopped
from echo.agent.control import StopListener, TaskControl, is_stop_command
from echo.agent.guard import Guard
from echo.agent.loop import OLD_SCREEN, AgentLoop, Budget
from echo.agent.perception import RawElement, Screen, compact
from echo.agent.skills import AgentSession, register_agent_skills
from echo.agent.task import ScreenTasks
from echo.core.executor import ToolExecutor
from echo.core.safety import PermissionPolicy
from echo.skills.base import Risk, Skill, SkillRegistry
from echo.speech.audio import AudioClip

WINDOW = (0, 0, 1000, 800)
BUTTON, EDIT, DOC = 50000, 50004, 50030
VSCODE, MY_NOTEPAD, NEW_NOTEPAD, SAVE_DIALOG = 10, 11, 2, 3


def screen(title, app, items=(), hwnd=1):
    raw = [RawElement(kind, name, (10, 40 * i, 210, 40 * i + 30), **kw)
           for i, (kind, name, kw) in enumerate(items, start=1)]
    return Screen(title, app, WINDOW, compact(raw, WINDOW)[0], 0, hwnd)


def notepad(title, hwnd):
    return screen(title, "notepad", [(DOC, "Text editor", {}), (BUTTON, "Bold", {})], hwnd)


SAVE = screen("Save as", "notepad", [(EDIT, "File name:", {}), (BUTTON, "Save", {})],
              SAVE_DIALOG)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class Control(TaskControl):
    """Waiting moves the fake clock instead of sleeping."""

    def __init__(self, clock):
        super().__init__()
        self.clock, self.waited = clock, 0.0

    def wait(self, seconds):
        self.clock.t += seconds
        self.waited += seconds
        return self.stopped


class World:
    """A fake desktop: windows by handle, the one in front, and the user's activity."""

    def __init__(self, screens, front):
        self.screens = {s.hwnd: s for s in screens}
        self.front = front
        self.idle: list[float] = []     # user_idle_seconds answers, then 60 s
        self.calls: list[tuple] = []
        self.should_stop = lambda: False
        self.on_type = None
        self.close_on_enter = False  # the Save as dialog closes on Enter

    def all_windows(self):
        return set(self.screens)

    def foreground(self):
        return self.front

    def user_idle_seconds(self):
        return self.idle.pop(0) if self.idle else 60.0

    def bring_to_front(self, hwnd):
        self.front = hwnd
        return True

    def find_window(self, name):
        for hwnd, s in self.screens.items():
            if name.lower() in s.title.lower() or name.lower() == s.app:
                return hwnd, s.title, s.app
        return None

    def _check(self, hwnd):
        if self.should_stop():
            raise Stopped()
        if self.front != hwnd:
            raise FocusLost()

    def click(self, hwnd, x, y, right=False, double=False):
        self._check(hwnd)
        self.calls.append(("click", hwnd))

    def scroll(self, hwnd, x, y, clicks, horizontal=False):
        self._check(hwnd)
        self.calls.append(("scroll", hwnd))

    def type_text(self, hwnd, text):
        if self.on_type is not None:
            self.on_type()
        self._check(hwnd)
        self.calls.append(("type", hwnd, text))

    def press(self, hwnd, keys):
        self._check(hwnd)
        self.calls.append(("press", hwnd, keys))
        if keys in ("ctrl+s", "ctrl+shift+s", "f12"):  # Save as dialog: a new window
            self.opened_from = hwnd
            self.screens[SAVE_DIALOG] = SAVE
            self.front = SAVE_DIALOG
        elif keys == "enter" and hwnd == SAVE_DIALOG and self.close_on_enter:
            del self.screens[SAVE_DIALOG]
            self.front = self.opened_from


class Reader:
    def __init__(self, world):
        self.world = world

    def read(self, hwnd=None):
        return self.world.screens[self.world.front]

    def focused_is_password(self):
        return False


def call(name, args=None, n=[0]):  # noqa: B006 - a counter for unique ids
    n[0] += 1
    return SimpleNamespace(id=f"c{n[0]}", function=SimpleNamespace(
        name=name, arguments=json.dumps(args or {})))


class Model:
    """Plays back a script: each turn is a list of (tool, args), a text, or a function."""

    def __init__(self, turns, clock=None, seconds_per_call=0.0):
        self.turns = list(turns)
        self.seen: list[list[dict]] = []
        self.clock, self.seconds = clock, seconds_per_call

    def __call__(self, messages, tools):
        self.seen.append([dict(m) for m in messages])
        if self.clock is not None:
            self.clock.t += self.seconds
        done = [("finish_task", {"summary": "Done.", "success": True})]
        turn = self.turns.pop(0) if self.turns else done
        if callable(turn):
            turn = turn()
        if isinstance(turn, str):
            return SimpleNamespace(content=turn, tool_calls=None)
        return SimpleNamespace(content=None, tool_calls=[call(n, a) for n, a in turn])


def build(turns, world, answer=True, budget=None, seconds_per_call=0.0):
    asked: list[str] = []
    said: list[str] = []

    def confirm(question):
        asked.append(question)
        return answer

    session = AgentSession(Reader(world), world, Guard())
    tools = register_agent_skills(SkillRegistry(), session)

    def open_app(app):
        if world.find_window("my notes"):  # Notepad opens as a tab in the user's window
            world.front = MY_NOTEPAD
        else:
            world.screens[NEW_NOTEPAD] = notepad("Untitled - Notepad", NEW_NOTEPAD)
            world.front = NEW_NOTEPAD
        return f"Opening {app}."

    tools.register(Skill("open_app", "Open a desktop application.", open_app,
                         {"type": "object", "properties": {"app": {"type": "string"}},
                          "required": ["app"]}, Risk.SAFE))
    clock = Clock()
    control = Control(clock)
    world.should_stop = lambda: control.stopped
    model = Model(turns, clock, seconds_per_call)
    loop = AgentLoop(model, ToolExecutor(tools, PermissionPolicy(confirm)), tools, session,
                     control, budget, say=said.append, clock=clock)
    tasks = ScreenTasks(loop, session, control, say=said.append)
    return SimpleNamespace(run=tasks.run, asked=asked, said=said, model=model,
                           control=control, session=session, clock=clock)


NOTEPAD_TASK = [
    [("open_app", {"app": "notepad"})],
    [("look_at_screen", {})],
    [("type_text", {"text": "milk\neggs"})],
    [("look_at_screen", {}), ("press_keys", {"keys": "ctrl+s"})],
    [("look_at_screen", {}), ("type_text", {"text": "list.txt", "press_enter": True})],
    [("look_at_screen", {})],
    [("finish_task", {"summary": "Saved list.txt in Notepad.", "success": True})],
]


def test_a_three_step_notepad_task_in_its_own_window():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    a = build(NOTEPAD_TASK, world)
    report = a.run("open notepad, write milk and eggs, save it as list.txt")
    assert report == "Task finished (4 steps): Saved list.txt in Notepad."
    assert world.calls == [("type", NEW_NOTEPAD, "milk\neggs"),
                           ("press", NEW_NOTEPAD, "ctrl+s"),
                           ("type", SAVE_DIALOG, "list.txt"), ("press", SAVE_DIALOG, "enter")]
    assert a.asked == [] and a.said == ["Okay, I'm on it."]
    assert a.session.existing is None and not a.control.running  # cleaned up


def test_old_screen_readings_are_dropped_to_save_tokens():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    a = build(NOTEPAD_TASK, world)
    a.run("notepad task")
    last = a.model.seen[-1]
    looks = [m["content"] for m in last if m["role"] == "tool"
             and m["content"].startswith(("Window:", OLD_SCREEN))]
    assert looks[:-1] == [OLD_SCREEN] * (len(looks) - 1)
    assert looks[-1].startswith("Window:")


def test_never_touches_a_window_that_was_open_before_the_task():
    # Notepad opens as a tab inside the user's own Notepad window (the 5.2 incident).
    mine = notepad("my notes - Notepad", MY_NOTEPAD)
    world = World([mine], front=MY_NOTEPAD)
    a = build([
        [("open_app", {"app": "notepad"})],
        [("look_at_screen", {})],
        [("type_text", {"text": "hello"})],
        [("focus_window", {"name": "my notes"})],
        [("finish_task", {"summary": "I couldn't get a window of my own.",
                          "success": False})],
    ], world, answer=False)
    report = a.run("open notepad and write hello")
    tool_results = [m["content"] for m in a.model.seen[-1] if m["role"] == "tool"]
    assert "No new window came to the front" in tool_results[0]
    assert "already open before this task" in tool_results[1]
    assert "Text editor" not in tool_results[1]           # its contents never reach the model
    assert "already open before this task" in tool_results[2]
    assert a.asked == ["Should I work in your open window 'my notes - Notepad'? "
                       "I may type or click in it."]
    assert world.calls == []                               # nothing typed anywhere
    assert report.startswith("Task not finished")


def test_a_window_the_user_agrees_to_can_be_used():
    world = World([notepad("my notes - Notepad", MY_NOTEPAD),
                   screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    a = build([
        [("focus_window", {"name": "my notes"})],
        [("look_at_screen", {})],
        [("type_text", {"text": "hello"})],
    ], world, answer=True)
    assert a.run("add hello to my notes").startswith("Task finished (2 steps)")
    assert world.calls == [("type", MY_NOTEPAD, "hello")]
    assert len(a.asked) == 1


def test_the_hotkey_stops_before_the_next_step():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    a = None

    def press_hotkey():
        a.control.stop("you pressed the hotkey")
        return [("type_text", {"text": "should never be typed"})]

    a = build([[("open_app", {"app": "notepad"})], [("look_at_screen", {})], press_hotkey],
              world)
    report = a.run("notepad")
    assert report.startswith("Task not finished (1 step): Stopped because you pressed the "
                             "hotkey.")
    assert world.calls == []


def test_stop_in_the_middle_of_typing():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    a = build(NOTEPAD_TASK, world)
    world.on_type = lambda: a.control.stop("you said stop")
    report = a.run("notepad")
    assert "Stopped because you said stop." in report
    assert world.calls == []          # the typing never started; nothing after it ran
    assert len(a.model.seen) == 3     # no model call after the stop


def test_step_budget():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    again = [("look_at_screen", {}), ("press_keys", {"keys": "ctrl+b"})]
    a = build([[("open_app", {"app": "notepad"})]] + [again] * 10, world,
              budget=Budget(max_steps=3))
    report = a.run("make it bold forever")
    assert "more steps than I'm allowed" in report and report.startswith("Task not finished")
    assert sum(1 for c in world.calls if c[0] == "press") == 2  # + open_app = 3 steps


def test_time_budget():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    a = build([[("look_at_screen", {})]] * 10, world, budget=Budget(max_seconds=30),
              seconds_per_call=12)
    assert "taking too long" in a.run("look around")


def test_waits_while_the_user_is_using_the_pc_and_that_time_doesnt_count():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    world.idle = [0.1] * 25          # ~5 s of the user typing
    a = build(NOTEPAD_TASK, world, budget=Budget(max_seconds=3))
    report = a.run("notepad")
    assert report.startswith("Task finished")
    assert a.said.count("I'll wait while you're using the PC.") == 1
    assert a.control.waited >= 4.0


def test_gives_up_if_the_user_stays_busy():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    world.idle = [0.1] * 10_000
    a = build(NOTEPAD_TASK, world, budget=Budget(max_pause=10))
    assert "You were using the PC for a while" in a.run("notepad")
    assert world.calls == []


class RateLimited(Exception):
    status_code = 429


def test_waits_out_a_rate_limit_instead_of_failing():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)

    def limited():
        raise RateLimited("rate limit reached, try again in 6.5s")

    a = build([limited] + NOTEPAD_TASK, world, budget=Budget(max_seconds=5))
    assert a.run("notepad").startswith("Task finished")
    assert a.control.waited >= 6.5
    assert sum("short break" in s for s in a.said) == 1


def test_a_model_that_keeps_failing_ends_the_task():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)

    def down():
        raise ConnectionError("no network")

    a = build([down] * 6, world)
    assert "lost touch with my language model" in a.run("notepad")


def test_one_task_at_a_time():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    a = build([], world)
    a.control.begin()
    assert a.run("another task") == "Not done: I'm already working on a task."


# -- "Echo, stop" ------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["Stop.", "Echo, stop!", "stop it now", "cancel that",
                                  "okay echo stop"])
def test_stop_commands(text):
    assert is_stop_command(text)


@pytest.mark.parametrize("text", ["", "the bus stop is near the station on main street",
                                  "go on", "start"])
def test_not_stop_commands(text):
    assert not is_stop_command(text)


class Mic:
    def __init__(self, seconds):
        self.seconds, self.calls = seconds, 0

    def record(self, max_wait=None, flush=True, announce=True):
        assert announce is False
        self.calls += 1
        return AudioClip(b"\0" * int(self.seconds * 32000), 16000)


class Words:
    def __init__(self, text):
        self.text, self.calls = text, 0

    def transcribe(self, clip):
        self.calls += 1
        return self.text


def test_stop_listener_hears_stop_and_steps_aside_for_questions():
    control = TaskControl()
    stopped = []
    mic = Mic(1.0)
    listener = StopListener(mic, Words("Echo, stop."), control,
                            on_stop=lambda: stopped.append(True))
    control.begin()
    with control.question():
        assert listener.check_once() is False   # Echo is asking something: hands off the mic
    assert mic.calls == 0
    listener._run()                              # hears "stop", then exits
    assert control.stopped and control.reason == "you said stop" and stopped == [True]


def test_stop_listener_skips_long_sentences_without_transcribing():
    words = Words("stop")
    listener = StopListener(Mic(6.0), words, TaskControl())
    assert listener.check_once() is False and words.calls == 0


def test_stop_only_counts_while_a_task_runs():
    control = TaskControl()
    control.stop()
    assert not control.stopped
    control.begin()
    control.stop("x")
    assert control.stopped
    control.end()
    assert not control.stopped and not control.running


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_windows_desktop_stops_on_request_and_tells_user_input_apart():
    from echo.agent.actions import WindowsDesktop

    desktop = WindowsDesktop()
    assert desktop.all_windows()
    assert desktop.user_idle_seconds() >= 0.0
    desktop.should_stop = lambda: True
    with pytest.raises(Stopped):
        desktop.type_text(desktop.foreground(), "never typed")


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_the_app_offers_one_task_skill_not_the_raw_screen_controls():
    pytest.importorskip("comtypes")
    from echo.agent.control import TaskControl
    from echo.app import build_agent
    from echo.brain.openai_brain import OpenAIBrain
    from echo.config import Settings
    from echo.skills.builtin import register_builtin_skills

    registry = register_builtin_skills(SkillRegistry())
    policy = PermissionPolicy()
    brain = OpenAIBrain(ToolExecutor(registry, policy), registry, "m", "s",
                        client=SimpleNamespace())
    mouth = SimpleNamespace(say=lambda text: None, stop=lambda: None)
    build_agent(Settings(), registry, policy, brain, SimpleNamespace(), mouth, TaskControl())
    assert "do_task_on_screen" in registry
    assert "type_text" not in registry and "click_element" not in registry


def test_click_a_field_then_type_and_refusals_dont_use_up_the_budget():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    a = build([
        [("open_app", {"app": "notepad"})],
        [("look_at_screen", {}), ("click_element", {"element": 1}), ("press_keys", {"keys": "end"}),
         ("type_text", {"text": "hi"}), ("press_keys", {"keys": "ctrl+s"})],  # 4th: refused
        [("click_element", {"element": 1})],                                  # refused
        [("finish_task", {"summary": "Typed hi.", "success": True})],
    ], world)
    assert a.run("notepad").startswith("Task finished (4 steps)")
    assert world.calls == [("click", NEW_NOTEPAD), ("press", NEW_NOTEPAD, "end"),
                           ("type", NEW_NOTEPAD, "hi")]


def test_only_an_explicit_success_counts_as_finished():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    a = build([[("finish_task", {"summary": "I couldn't find the field."})]], world)
    assert a.run("x").startswith("Task not finished (0 steps): I couldn't find the field.")


@pytest.mark.parametrize("success, finished", [("true", True), (" True ", True),
                                               ("false", False), ("yes", False)])
def test_success_written_as_text_still_counts(success, finished):
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    a = build([[("finish_task", {"summary": "Saved.", "success": success})]], world)
    assert a.run("x").startswith("Task finished" if finished else "Task not finished")


@pytest.mark.parametrize("text, expected", [
    ('{"success": true, "summary": "Saved it."}', "Task finished (0 steps): Saved it."),
    ('{"name": "finish_task", "arguments": {"summary": "Saved.", "success": true}}',
     "Task finished (0 steps): Saved."),
    ('{"summary": "Couldn\'t."}', "Task not finished (0 steps): Couldn't."),
    ("May I click Save for you?", "Task not finished (0 steps): May I click Save for you?"),
])
def test_a_finish_written_as_text_and_a_question_instead_of_acting(text, expected):
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    assert build([text], world).run("x") == expected


def test_what_echo_says_after_a_task_is_the_tasks_own_report():
    from echo.agent.task import spoken

    assert spoken("Task finished (3 steps): Saved list.txt.") == "Saved list.txt."
    assert spoken("Task not finished (1 step): Stopped because you said stop. Done before "
                  "that: Opening notepad.") == ("I didn't finish that. Stopped because you "
                                                "said stop. What I did do: Opening notepad.")


def test_the_brain_cant_reword_a_task_that_wasnt_finished(executor=None):
    from echo.brain.openai_brain import OpenAIBrain
    from echo.core.conversation import Conversation

    registry = SkillRegistry()
    registry.register(Skill("do_task_on_screen", "screen task",
                            lambda task: "I didn't finish that. No window opened.",
                            {"type": "object", "properties": {"task": {"type": "string"}}},
                            Risk.SAFE, final_reply=True))
    calls = [SimpleNamespace(content=None, tool_calls=[call("do_task_on_screen",
                                                             {"task": "move files"})]),
             SimpleNamespace(content="All done! I moved them.", tool_calls=None)]
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=lambda **kw: SimpleNamespace(choices=[SimpleNamespace(message=calls.pop(0))]))))
    brain = OpenAIBrain(ToolExecutor(registry, PermissionPolicy()), registry, "m", "s",
                        client=client)
    conversation = Conversation()
    conversation.add_user("move my homework")
    assert brain.respond(conversation) == "I didn't finish that. No window opened."


def test_switching_to_an_app_prefers_the_window_this_task_opened():
    mine = screen("New Tab - Google Chrome", "chrome", hwnd=20)   # the user's, open before
    world = World([mine], front=20)
    world.find_windows = lambda name: [(h, s.title, s.app) for h, s in world.screens.items()
                                       if s.app == name.lower()]
    a = build([], world)
    a.session.begin_task()
    world.screens[21] = screen("New Tab - Google Chrome", "chrome", hwnd=21)  # Echo's
    assert a.session.find("chrome")[0] == 21
    del world.screens[21]
    assert a.session.find("chrome")[0] == 20  # only the user's: found, but it will ask


def test_an_empty_model_reply_gets_one_more_try():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    a = build(["", [("finish_task", {"summary": "Done.", "success": True})]], world)
    assert a.run("x") == "Task finished (0 steps): Done."
    b = build(["", ""], world)
    assert b.run("x").startswith("Task not finished (0 steps): I stopped without finishing.")


def test_save_file_as_uses_the_standard_dialog(tmp_path):
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    world.close_on_enter = True
    target = str(tmp_path / "list.txt")
    a = build([
        [("open_app", {"app": "notepad"})],
        [("look_at_screen", {}), ("type_text", {"text": "milk"})],
        [("look_at_screen", {}), ("save_file_as", {"path": target})],
        [("finish_task", {"summary": "Saved.", "success": True})],
    ], world)
    assert a.run("notepad").startswith("Task finished (3 steps)")
    assert world.calls[1:] == [("press", NEW_NOTEPAD, "ctrl+shift+s"),
                               ("press", SAVE_DIALOG, "ctrl+a"),
                               ("type", SAVE_DIALOG, target), ("press", SAVE_DIALOG, "enter")]
    assert a.asked == []


def test_save_file_as_asks_before_replacing_a_file(tmp_path):
    existing = tmp_path / "list.txt"
    existing.write_text("old")
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    a = build([
        [("open_app", {"app": "notepad"})],
        [("look_at_screen", {}), ("save_file_as", {"path": str(existing)})],
    ], world, answer=False)
    a.run("notepad")
    assert a.asked == ["list.txt already exists. Should I replace it?"]
    assert world.calls == []


def test_file_work_is_sent_back_to_the_file_tools():
    world = World([screen("main.py - VS Code", "code", hwnd=VSCODE)], front=VSCODE)
    a = build([], world)
    reply = a.run("Find this week's homework PDFs in Downloads, make a CS240 folder and "
                  "move them into it")
    assert reply.startswith("Not done: that's file work.")
    assert a.model.seen == []  # the model was never even asked


def test_a_refusal_goes_back_to_the_model_so_it_can_use_the_right_tools():
    from echo.brain.openai_brain import OpenAIBrain
    from echo.core.conversation import Conversation

    registry = SkillRegistry()
    registry.register(Skill("do_task_on_screen", "screen task",
                            lambda task: "Not done: that's file work. Use the file tools.",
                            {"type": "object", "properties": {"task": {"type": "string"}}},
                            Risk.SAFE, final_reply=True))
    registry.register(Skill("create_folder", "make a folder", lambda name: "Created CS240.",
                            {"type": "object", "properties": {"name": {"type": "string"}}}))
    calls = [SimpleNamespace(content=None, tool_calls=[call("do_task_on_screen",
                                                             {"task": "make a folder"})]),
             SimpleNamespace(content=None, tool_calls=[call("create_folder",
                                                             {"name": "CS240"})]),
             SimpleNamespace(content="Made the CS240 folder.", tool_calls=None)]
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=lambda **kw: SimpleNamespace(choices=[SimpleNamespace(message=calls.pop(0))]))))
    brain = OpenAIBrain(ToolExecutor(registry, PermissionPolicy()), registry, "m", "s",
                        client=client)
    conversation = Conversation()
    conversation.add_user("make a CS240 folder")
    assert brain.respond(conversation) == "Made the CS240 folder."


@pytest.mark.parametrize("task, file_work", [
    ("Open File Explorer to the EchoTest Downloads folder, then drag and drop "
     "Homework 6 - Graphs.pdf, HW5 Union-Find.pdf and HW1 Intro.pdf into the CS240 subfolder.",
     True),
    ("Put the PDFs into the CS240 folder", True),
    ("Open Notepad, write a shopping list and save it as list.txt", False),
    ("In Chrome, search for union find and open the first result", False),
])
def test_dragging_files_and_file_explorer_count_as_file_work(task, file_work):
    from echo.agent.task import APP_WORK, FILE_WORK

    sent_back = bool(FILE_WORK.search(task)) and not APP_WORK.search(task)
    assert sent_back is file_work
