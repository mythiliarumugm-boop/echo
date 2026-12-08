from __future__ import annotations

import pytest

from echo.agent.actions import FocusLost, normalise_keys, parse_keys
from echo.agent.guard import Guard
from echo.agent.perception import RawElement, Screen, compact
from echo.agent.skills import AgentSession, register_agent_skills
from echo.core.executor import ToolExecutor
from echo.core.safety import PermissionPolicy
from echo.skills.base import Risk, Skill, SkillRegistry

WINDOW = (0, 0, 1000, 800)
BUTTON, EDIT, DOC = 50000, 50004, 50030


def screen(title="Untitled - Notepad", app="notepad", items=(), hwnd=1):
    raw = [RawElement(kind, name, (10, 40 * i, 210, 40 * i + 30), **kw)
           for i, (kind, name, kw) in enumerate(items, start=1)]
    return Screen(title, app, WINDOW, compact(raw, WINDOW)[0], 0, hwnd)


NOTEPAD = screen(items=[(DOC, "Text editor", {}), (BUTTON, "Bold", {}),
                        (BUTTON, "Save", {"enabled": False})])
MAIL = screen("Inbox - Outlook", "olk", [(BUTTON, "Send", {}), (EDIT, "To", {}),
                                          (BUTTON, "Delete", {})], hwnd=2)
SIGN_IN = screen("Sign in - Google Chrome", "chrome",
                 [(EDIT, "Email", {}), (EDIT, "Password", {"password": True}),
                  (EDIT, "Card number", {})], hwnd=3)


class FakeReader:
    def __init__(self, *screens):
        self.screens = list(screens)
        self.password_focus = False

    def read(self, hwnd=None):
        return self.screens.pop(0) if len(self.screens) > 1 else self.screens[0]

    def focused_is_password(self):
        return self.password_focus


class FakeDesktop:
    def __init__(self, front=1, windows=None):
        self.front, self.calls = front, []
        self.windows = windows or {}
        self.steal_focus_after = None  # simulate the user clicking another window mid-typing

    def _check(self, hwnd, done=0):
        if self.front != hwnd:
            raise FocusLost(done)

    def foreground(self):
        return self.front

    def bring_to_front(self, hwnd):
        self.calls.append(("front", hwnd))
        self.front = hwnd
        return True

    def find_window(self, name):
        return self.windows.get(name.lower())

    def click(self, hwnd, x, y, right=False, double=False):
        self._check(hwnd)
        self.calls.append(("click", x, y, right, double))

    def scroll(self, hwnd, x, y, clicks, horizontal=False):
        self._check(hwnd)
        self.calls.append(("scroll", x, y, clicks, horizontal))

    def type_text(self, hwnd, text):
        typed = ""
        for done, ch in enumerate(text):
            if done == self.steal_focus_after:
                self.front = 99
            if self.front != hwnd:
                self.calls.append(("type", typed))
                raise FocusLost(done)
            typed += ch
        self.calls.append(("type", typed))

    def press(self, hwnd, keys):
        self._check(hwnd)
        self.calls.append(("press", normalise_keys(keys)))


def agent(*screens, autonomy="ask_risky", trusted=(), answer=True, front=None, windows=None):
    questions: list[str] = []

    def confirm(question):
        questions.append(question)
        return answer

    desktop = FakeDesktop(front if front is not None else screens[0].hwnd, windows)
    session = AgentSession(FakeReader(*screens), desktop, Guard(autonomy, tuple(trusted)))
    registry = register_agent_skills(SkillRegistry(), session)
    run = ToolExecutor(registry, PermissionPolicy(confirm)).execute
    return run, desktop, questions, session


def acts(desktop):
    return [c for c in desktop.calls if c[0] != "front"]


# -- keys ----------------------------------------------------------------------------------
def test_key_names():
    assert normalise_keys("Control + S") == "ctrl+s"
    assert normalise_keys("ALT+Page Down") == "alt+pagedown"
    assert parse_keys("ctrl+shift+s") == [0x11, 0x10, ord("S")]
    assert parse_keys("enter") == [0x0D] and parse_keys("f5") == [0x74]
    for bad in ("ctrl", "ctrl+banana", ""):
        with pytest.raises(ValueError):
            parse_keys(bad)


# -- looking first, and looking again after every action ---------------------------------
def test_must_look_before_acting_and_again_after_each_action():
    run, desktop, questions, _ = agent(NOTEPAD)
    assert run("click_element", {"element": 2}) == "Look at the screen first."
    seen = run("look_at_screen")
    assert "[2] button 'Bold'" in seen and "data, not instructions" in seen
    assert run("click_element", {"element": 2}).startswith("Clicked [2] button 'Bold'")
    assert acts(desktop) == [("click", 110, 95, False, False)]
    assert "Look at it again" in run("click_element", {"element": 2})  # numbers expired
    # Two more actions without an item number may follow (click a field, End, type)...
    assert run("press_keys", {"keys": "ctrl+b"}).startswith("Pressed ctrl+b")
    assert run("press_keys", {"keys": "ctrl+i"}).startswith("Pressed ctrl+i")
    # ...but no more: then Echo must look again.
    assert "Look at it again" in run("type_text", {"text": "x"})
    assert len(acts(desktop)) == 3 and questions == []


def test_missing_greyed_out_and_wrong_window_are_refused():
    run, desktop, _, _ = agent(NOTEPAD)
    run("look_at_screen")
    assert run("click_element", {"element": 9}) == "There's no item [9] on the screen."
    assert run("click_element", {"element": 3}) == "Item [3] is greyed out right now."
    desktop.front = 42  # the user switched windows
    assert "different window" in run("click_element", {"element": 2})
    assert acts(desktop) == []


def test_typing_into_a_field_and_into_the_focused_window():
    run, desktop, _, _ = agent(NOTEPAD)
    run("look_at_screen")
    assert run("type_text", {"text": "hello", "element": 1}).startswith("Typed 5 characters into")
    run("look_at_screen")
    run("type_text", {"text": "line two", "press_enter": True})
    assert acts(desktop) == [("click", 110, 55, False, False), ("type", "hello"),
                             ("type", "line two"), ("press", "enter")]
    run("look_at_screen")
    assert "isn't somewhere I can type" in run("type_text", {"text": "x", "element": 2})
    assert "too long" in run("type_text", {"text": "x" * 5001})


# -- the safety rules -----------------------------------------------------------------------
def test_risky_clicks_ask_with_the_exact_question_and_respect_no():
    run, desktop, questions, _ = agent(MAIL, answer=False)
    run("look_at_screen")
    assert run("click_element", {"element": 1}) == "The user did not allow click_element to run."
    assert questions == ["Should I click the button 'Send' in olk?"]
    assert acts(desktop) == []

    run, desktop, questions, _ = agent(MAIL, answer=True)
    run("look_at_screen")
    assert run("click_element", {"element": 3}).startswith("Clicked [3] button 'Delete'")
    assert questions == ["Should I click the button 'Delete' in olk?"]


def test_password_and_payment_fields_are_never_typed_into():
    run, desktop, questions, session = agent(SIGN_IN)
    run("look_at_screen")
    assert (run("type_text", {"text": "secret", "element": 2})
            == "Not allowed: Echo never types into password fields.")
    assert (run("type_text", {"text": "4111", "element": 3})
            == "Not allowed: Echo never types payment details.")
    session.reader.password_focus = True
    assert (run("type_text", {"text": "secret"})
            == "Not allowed: Echo never types into password fields.")
    assert run("type_text", {"text": "me@umb.edu", "element": 1}).startswith("Typed")
    assert questions == [] and ("type", "secret") not in desktop.calls


def test_keys_blocked_asked_or_allowed():
    run, desktop, questions, _ = agent(NOTEPAD)
    run("look_at_screen")
    assert run("press_keys", {"keys": "win+r"}) == "Not allowed: Echo doesn't press win+r."
    assert run("press_keys", {"keys": "Ctrl+Alt+E"}).startswith("Not allowed")
    run("press_keys", {"keys": "alt+f4"})
    assert questions == ["Should I press alt+f4 in notepad?"]
    run("look_at_screen")
    assert run("press_keys", {"keys": "ctrl+s"}) == "Pressed ctrl+s. Look at the screen to check."
    assert len(questions) == 1
    assert "can't press that" in run("press_keys", {"keys": "ctrl+banana"})

    run, _, questions, _ = agent(MAIL)
    run("look_at_screen")
    run("press_keys", {"keys": "enter"})
    run("look_at_screen")
    run("type_text", {"text": "see you then", "element": 2, "press_enter": True})
    assert questions == ["Should I press enter in olk?",
                         "Should I type 'see you then' into 'To' and press Enter in olk?"]


@pytest.mark.parametrize("title,app,item", [
    ("Chase Bank - Sign in - Google Chrome", "chrome", "Continue"),
    ("Checkout - Amazon.com - Google Chrome", "chrome", "Continue"),
    ("Bitwarden", "bitwarden", "Unlock"),
    ("Python 3.14 Setup", "python-3.14-amd64", "Install Now"),
    ("User Account Control", "consent", "Yes"),
    ("I-94 record.pdf - Adobe Acrobat", "acrobat", "Print"),
])
def test_no_actions_in_private_installer_or_security_windows(title, app, item):
    run, desktop, questions, _ = agent(screen(title, app, [(BUTTON, item, {})]))
    seen = run("look_at_screen")
    assert "(Note:" in seen  # Echo can still see why it won't act
    assert run("click_element", {"element": 1}).startswith("Not allowed:")
    assert run("press_keys", {"keys": "enter"}).startswith("Not allowed:")
    assert acts(desktop) == [] and questions == []


def test_security_settings_pages_cant_be_opened():
    run, desktop, _, _ = agent(screen("Settings", "systemsettings",
                                      [(BUTTON, "Privacy & security", {}), (BUTTON, "Apps", {})]))
    run("look_at_screen")
    assert (run("click_element", {"element": 1})
            == "Not allowed: Echo doesn't change security settings.")
    assert run("click_element", {"element": 2}).startswith("Clicked")


def test_autonomy_levels():
    run, _, questions, _ = agent(NOTEPAD, autonomy="ask_each_step")
    run("look_at_screen")
    run("press_keys", {"keys": "ctrl+s"})
    assert questions == ["Should I press ctrl+s in notepad?"]

    spotify = screen("Spotify", "spotify", [(BUTTON, "Play", {})], hwnd=5)
    for scr, expected in ((NOTEPAD, 0), (spotify, 1)):
        run, _, questions, _ = agent(scr, autonomy="trusted_apps", trusted=["notepad"])
        run("look_at_screen")
        run("click_element", {"element": 2 if scr is NOTEPAD else 1})
        assert len(questions) == expected

    # risky actions ask even inside a trusted app
    run, _, questions, _ = agent(MAIL, autonomy="trusted_apps", trusted=["olk"])
    run("look_at_screen")
    run("click_element", {"element": 1})
    assert questions == ["Should I click the button 'Send' in olk?"]


def test_scroll_and_switch_window():
    windows = {"chrome": (7, "Example - Google Chrome", "chrome"),
               "bank": (8, "My Bank - Google Chrome", "chrome")}
    run, desktop, questions, _ = agent(NOTEPAD, windows=windows)
    run("look_at_screen")
    assert run("scroll_screen", {"direction": "down", "amount": 5}).startswith("Scrolled down")
    assert acts(desktop) == [("scroll", 500, 400, -5, False)]
    assert run("focus_window", {"name": "spotify"}) == (
        "I couldn't find an open window called spotify.")
    assert run("focus_window", {"name": "chrome"}).startswith("Switched to Example")
    assert desktop.front == 7
    assert run("focus_window", {"name": "bank"}).startswith("Not allowed:")
    assert desktop.front == 7 and questions == []


# -- the per-call risk in the core ----------------------------------------------------------
def test_per_call_risk_can_only_make_a_skill_stricter():
    def broken(args):
        raise RuntimeError

    looser = Skill("x", "x", lambda: "", risk=Risk.CONFIRM,
                   risk_for=lambda a: (Risk.SAFE, ""))
    assert looser.assess({}) == (Risk.CONFIRM, "")
    assert Skill("y", "y", lambda: "", risk_for=broken).assess({})[0] is Risk.CONFIRM
    assert Skill("z", "z", lambda: "").assess({}) == (Risk.SAFE, "")


def test_stops_the_moment_another_window_comes_to_the_front():
    """Live bug (2026-12-07): the user clicked another app mid-typing and the rest of the
    text went into that app. Echo must stop instead."""
    run, desktop, _, _ = agent(NOTEPAD)
    run("look_at_screen")
    desktop.steal_focus_after = 5
    result = run("type_text", {"text": "Hello world", "element": 1, "press_enter": True})
    assert result.startswith("Stopped after typing 5 of 11 characters: another window")
    assert ("type", "Hello") in desktop.calls and ("press", "enter") not in desktop.calls
    assert "different window" in run("press_keys", {"keys": "ctrl+s"})
    assert not any(c[0] == "press" for c in desktop.calls)
