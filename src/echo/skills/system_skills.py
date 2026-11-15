"""System-control skills (Phase 3.3). Lock, sleep and closing apps ask first (CONFIRM)."""

from __future__ import annotations

from echo.skills.base import Risk, Skill, SkillRegistry
from echo.system.windows import (
    APPS,
    VK_D,
    VK_LWIN,
    VK_MEDIA_NEXT,
    VK_MEDIA_PLAY_PAUSE,
    VK_MEDIA_PREV,
    VK_MEDIA_STOP,
    VK_SNAPSHOT,
    VK_VOLUME_DOWN,
    VK_VOLUME_MUTE,
    VK_VOLUME_UP,
    VOLUME_STEP_PERCENT,
    SystemControl,
    app_key,
)

DEFAULT_STEP = 10  # "turn it up" = +10 %


def _schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required}


def _clamp(value, low: int = 0, high: int = 100) -> int:
    return max(low, min(high, int(round(float(value)))))


def register_system_skills(registry: SkillRegistry, system: SystemControl) -> SkillRegistry:
    # -- volume & media ----------------------------------------------------------------
    def volume(action: str, level: float | None = None) -> str:
        action = action.lower().strip()
        if action == "set":
            if level is None:
                return "Tell me the level, from 0 to 100."
            target = _clamp(level)
            system.press(VK_VOLUME_DOWN, 100 // VOLUME_STEP_PERCENT)   # to 0, then up
            system.press(VK_VOLUME_UP, target // VOLUME_STEP_PERCENT)
            return f"Volume set to {target} percent."
        if action in ("up", "down"):
            step = _clamp(level if level is not None else DEFAULT_STEP, 2, 100)
            system.press(VK_VOLUME_UP if action == "up" else VK_VOLUME_DOWN,
                         max(1, step // VOLUME_STEP_PERCENT))
            return f"Volume {action} by about {step} percent."
        if action in ("mute", "unmute", "toggle mute"):
            system.press(VK_VOLUME_MUTE)
            return "Toggled mute."
        return "Volume actions are up, down, set, mute and unmute."

    def media(action: str) -> str:
        keys = {"play": VK_MEDIA_PLAY_PAUSE, "pause": VK_MEDIA_PLAY_PAUSE,
                "play_pause": VK_MEDIA_PLAY_PAUSE, "next": VK_MEDIA_NEXT,
                "previous": VK_MEDIA_PREV, "stop": VK_MEDIA_STOP}
        vk = keys.get(action.lower().strip().replace(" ", "_"))
        if vk is None:
            return "Media actions are play, pause, next, previous and stop."
        system.press(vk)
        return {"next": "Next track.", "previous": "Previous track.",
                "stop": "Stopped."}.get(action.lower(), "Toggled play and pause.")

    # -- brightness --------------------------------------------------------------------
    def brightness(action: str, level: float | None = None) -> str:
        action = action.lower().strip()
        current = system.get_brightness()
        if action == "get":
            return ("I can't read the brightness on this screen." if current is None
                    else f"Brightness is {current} percent.")
        if action == "set":
            if level is None:
                return "Tell me the brightness level, from 0 to 100."
            target = _clamp(level)
        elif action in ("up", "down"):
            if current is None:
                return "I can't control the brightness of this screen (external monitor?)."
            step = _clamp(level if level is not None else DEFAULT_STEP, 1, 100)
            target = _clamp(current + step if action == "up" else current - step)
        else:
            return "Brightness actions are get, set, up and down."
        if not system.set_brightness(target):
            return "I can't control the brightness of this screen (external monitor?)."
        return f"Brightness set to {target} percent."

    # -- apps & windows ----------------------------------------------------------------
    def close_question(args: dict) -> str:
        key = app_key(str(args.get("app", "")))
        name = key.title() if key else str(args.get("app"))
        return f"Should I close {name}? Any unsaved work will prompt you to save."

    def close_app(app: str) -> str:
        key = app_key(app)
        if key is None or not APPS[key][1]:
            return f"I can't close {app}. I can close: " + ", ".join(
                k for k, v in APPS.items() if v[1]) + "."
        if not system.close(APPS[key][1]):
            return f"{key.title()} doesn't seem to be open."
        return f"Asked {key.title()} to close."

    def switch_to_app(app: str) -> str:
        key = app_key(app)
        hint = APPS[key][2] if key else app
        if not system.focus(hint):
            return f"I couldn't find an open {hint} window."
        return f"Switched to {hint}."

    def show_desktop() -> str:
        system.hotkey(VK_LWIN, VK_D)
        return "Showing the desktop."

    def take_screenshot() -> str:
        system.hotkey(VK_LWIN, VK_SNAPSHOT)
        return "Screenshot saved to Pictures, Screenshots."

    # -- power -------------------------------------------------------------------------
    def lock_pc() -> str:
        system.lock()
        return "Locking the PC."

    def sleep_pc() -> str:
        system.sleep()
        return "Going to sleep."

    level = {"type": ["number", "null"], "description": "0-100, or the step for up/down"}
    for skill in (
        Skill("volume", "Change the system volume: up, down, set (to a level), mute, unmute.",
              volume, _schema({"action": {"type": "string",
                                          "enum": ["up", "down", "set", "mute", "unmute"]},
                               "level": level}, ["action"])),
        Skill("media", "Control music/video playback: play, pause, next, previous, stop.",
              media, _schema({"action": {"type": "string",
                                         "enum": ["play", "pause", "next", "previous", "stop"]}},
                             ["action"])),
        Skill("brightness", "Read or change screen brightness: get, set, up, down.",
              brightness, _schema({"action": {"type": "string",
                                              "enum": ["get", "set", "up", "down"]},
                                   "level": level}, ["action"])),
        Skill("switch_to_app", "Bring an open app's window to the front.",
              switch_to_app, _schema({"app": {"type": "string"}}, ["app"])),
        Skill("show_desktop", "Minimise everything and show the desktop.", show_desktop),
        Skill("take_screenshot", "Take a screenshot of the whole screen (saved to Pictures).",
              take_screenshot),
        Skill("close_app", "Close an app. Asks the user first; unsaved work prompts to save.",
              close_app, _schema({"app": {"type": "string"}}, ["app"]),
              Risk.CONFIRM, close_question),
        Skill("lock_pc", "Lock the computer. Asks the user first.", lock_pc,
              risk=Risk.CONFIRM, confirm_question=lambda a: "Should I lock the PC now?"),
        Skill("sleep_pc", "Put the computer to sleep. Asks the user first.", sleep_pc,
              risk=Risk.CONFIRM, confirm_question=lambda a: "Should I put the PC to sleep now?"),
    ):
        registry.register(skill)
    return registry
