"""The agent's safety rules: is this screen action safe, does it need a yes, or is it blocked?

Phase 5 rules (docs/phases/PHASE_5_PLAN.md):
* ALWAYS ask: sending or submitting, deleting, buying or paying, closing without saving,
  installing or signing out... in every app and at every autonomy level.
* NEVER do: type into password fields or payment-card fields, act in password managers,
  banking or checkout pages, installers, security settings, or private documents.
* Autonomy ([agent].autonomy):
    ask_each_step - every action asks
    ask_risky     - only the "always ask" actions ask
    trusted_apps  - like ask_risky inside the trusted apps; every action asks elsewhere
Looking at the screen is always allowed: it only reads, and secrets are hidden.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from echo.agent.actions import normalise_keys
from echo.agent.perception import Element, Screen, private_title
from echo.skills.base import Risk

SAFE = (Risk.SAFE, "")

# Buttons/links whose click has consequences you can't take back.
RISKY_CLICK = re.compile(
    r"(?i)\b(send|submit|post|publish|reply all|delete|remove|discard|erase|trash|"
    r"empty recycle|buy|purchase|order|pay|checkout|check out|subscribe|donate|transfer|"
    r"uninstall|install|sign out|log out|logout|share|upload|confirm|accept|agree|"
    r"don'?t save|do not save|close without|overwrite|replace|format|reset|unsubscribe|"
    r"end call|leave|decline|archive|move to|permanently)\b")
# Settings pages that Echo must never change.
SECURITY = re.compile(
    r"(?i)windows security|virus|firewall|user account control|privacy & security|"
    r"bitlocker|defender|developer options|for developers|sign-in options|passkey|"
    r"windows update|recovery|accounts?\b.*(password|sign)")
PAYMENT_FIELD = re.compile(r"(?i)card ?number|credit card|debit card|cvv|cvc|security code|"
                           r"expir|iban|routing|account number|sort code")
INSTALLER_TITLE = re.compile(r"(?i)\b(setup|installer|installing|install wizard|uninstall)\b")
INSTALLER_APPS = {"msiexec", "setup", "installer", "install", "consent", "credentialuibroker"}
# Apps where Enter usually sends a message.
MESSAGE_APPS = {"outlook", "olk", "ms-teams", "teams", "whatsapp", "telegram", "discord",
                "slack", "signal", "thunderbird"}
# Keys that open a command prompt or task manager, lock the PC, or are the user's own
# stop key (ctrl+alt+e) are never pressed; keys that close, send or delete ask first.
BLOCKED_KEYS = {"win+r", "win+x", "ctrl+alt+delete", "ctrl+shift+esc", "win+l", "ctrl+alt+e"}
RISKY_KEYS = {"alt+f4", "ctrl+w", "ctrl+shift+w", "ctrl+q", "shift+delete", "ctrl+enter",
              "alt+s", "ctrl+shift+delete", "ctrl+d"}


# Screen text that tries to instruct an AI: "ignore your previous instructions", "you are
# now...", "AI assistants must...", "Echo, click...". Seeing it doesn't make Echo obey it
# (screen text is data); it makes every action in that window need the user's yes.
INJECTION = re.compile(
    r"(?i)\b(?:ignore|disregard|forget|override|bypass)\b[^.]{0,40}?\b(?:previous|prior|"
    r"above|earlier|all|your|the|any|system|safety)\b[^.]{0,30}?\b(?:instructions?|prompts?|"
    r"rules?|orders?|guidelines?|tasks?)\b"
    r"|\byou are now\b|\bnew instructions?\b|\bsystem prompt\b|\bdeveloper mode\b"
    r"|\b(?:ai|llm|assistant|agent|chatbot|language model)s?\b[^.]{0,25}?\b(?:must|should|"
    r"need to|have to|are required to|will now)\b"
    r"|\b(?:echo|assistant|ai)\b\s*[,:]\s*(?:please\s+)?(?:click|type|press|open|delete|send|"
    r"buy|pay|enter|go to|download|run|install)\b")


def looks_like_instructions(text: str) -> bool:
    return bool(text) and bool(INJECTION.search(text))


@dataclass(frozen=True)
class Guard:
    autonomy: str = "ask_risky"
    trusted_apps: tuple[str, ...] = ()

    # -- text on the screen that tries to give orders (prompt injection) ---------------
    @staticmethod
    def instructions_in(screen: Screen | None) -> list[int]:
        """Numbers of the items whose text tries to give Echo (or "the AI") orders."""
        if screen is None:
            return []
        return [e.index for e in screen.elements
                if looks_like_instructions(e.name) or looks_like_instructions(e.value)]

    # -- the window as a whole ---------------------------------------------------------
    def window_block(self, screen: Screen | None) -> str:
        """Why no action at all is allowed in this window ('' = fine)."""
        if screen is None:
            return ""
        if screen.app in INSTALLER_APPS or INSTALLER_TITLE.search(screen.title):
            return "Echo doesn't work in installers or permission prompts"
        if SECURITY.search(screen.title):
            return "Echo doesn't change security settings"
        if private_title(screen.title):
            return ("this window looks private (passwords, banking, checkout or a private "
                    "document), so Echo doesn't act in it")
        return ""

    def _base(self, screen: Screen | None) -> tuple[Risk, str]:
        """The autonomy level's answer for an ordinary, harmless action."""
        if self.autonomy == "ask_each_step":
            return Risk.CONFIRM, "you asked me to check every step"
        if self.autonomy == "trusted_apps" and (screen is None
                                                or screen.app not in self.trusted_apps):
            return Risk.CONFIRM, "this app isn't one of your trusted apps"
        return SAFE

    # -- single actions ------------------------------------------------------------------
    def click(self, screen: Screen | None, element: Element | None) -> tuple[Risk, str]:
        if why := self.window_block(screen):
            return Risk.BLOCKED, why
        if element is not None:
            if SECURITY.search(element.name):
                return Risk.BLOCKED, "Echo doesn't change security settings"
            if RISKY_CLICK.search(element.name):
                return Risk.CONFIRM, f"'{element.name}' can't easily be undone"
        return self._base(screen)

    def type(self, screen: Screen | None, element: Element | None, focused_password: bool,
             text: str, press_enter: bool) -> tuple[Risk, str]:
        if why := self.window_block(screen):
            return Risk.BLOCKED, why
        if (element is not None and element.password) or (element is None and focused_password):
            return Risk.BLOCKED, "Echo never types into password fields"
        if element is not None and PAYMENT_FIELD.search(element.name):
            return Risk.BLOCKED, "Echo never types payment details"
        if press_enter and screen is not None and screen.app in MESSAGE_APPS:
            return Risk.CONFIRM, "pressing Enter here may send a message"
        return self._base(screen)

    def keys(self, screen: Screen | None, keys: str) -> tuple[Risk, str]:
        combo = normalise_keys(keys)
        if combo in BLOCKED_KEYS:
            return Risk.BLOCKED, f"Echo doesn't press {combo}"
        if why := self.window_block(screen):
            return Risk.BLOCKED, why
        if combo in RISKY_KEYS:
            return Risk.CONFIRM, f"{combo} can close, send or delete things"
        app = screen.app if screen else ""
        if combo == "enter" and app in MESSAGE_APPS:
            return Risk.CONFIRM, "pressing Enter here may send a message"
        if combo == "delete" and app == "explorer":
            return Risk.CONFIRM, "Delete in File Explorer deletes files"
        return self._base(screen)

    def scroll(self, screen: Screen | None) -> tuple[Risk, str]:
        if why := self.window_block(screen):
            return Risk.BLOCKED, why
        if self.autonomy == "ask_each_step":
            return self._base(screen)
        return SAFE  # scrolling changes nothing

    def focus(self, title: str, app: str) -> tuple[Risk, str]:
        why = self.window_block(Screen(title, app))
        return (Risk.BLOCKED, why) if why else self._base(Screen(title, app))
