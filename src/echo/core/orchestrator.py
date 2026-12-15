"""The main loop: hear -> think -> speak."""

from __future__ import annotations

import datetime
import logging
import re

from echo.brain.base import Brain
from echo.channels.base import InputChannel, OutputChannel
from echo.core.conversation import Conversation
from echo.core.notices import ServiceNotices
from echo.errors import EchoError
from echo.speech.wake_phrase import WAKE_PHRASE, is_quit_command, is_sleep_command

log = logging.getLogger(__name__)

EXIT_WORDS = {"bye", "goodbye", "exit", "quit", "shutdown"}
YES_WORDS = {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm", "proceed",
             "allowed", "allows", "go"}
NO_WORDS = {"no", "nope", "don't", "dont", "not", "cancel", "stop", "never"}


def greeting(now: datetime.datetime | None = None) -> str:
    hour = (now or datetime.datetime.now()).hour
    if hour < 12:
        return "Good morning"
    if hour < 17:
        return "Good afternoon"
    return "Good evening"


_SPEECH_CLEANUP = str.maketrans({
    " ": " ", " ": " ", " ": " ",  # exotic spaces
    "‘": "'", "’": "'", "“": '"', "”": '"',  # curly quotes
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": " - ",  # dashes
    "*": "", "#": "", "`": "",  # markdown the model shouldn't have sent
})


_GLUED_SENTENCE = re.compile(r"(?<=[a-z0-9][.!?])(?=[A-Z])")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def clean_for_speech(text: str) -> str:
    """Normalise LLM output into plain text that consoles and TTS voices handle well.

    Also drops a sentence the model accidentally repeated, so it isn't spoken twice.
    """
    text = " ".join(text.translate(_SPEECH_CLEANUP).split())
    text = _GLUED_SENTENCE.sub(" ", text)  # "components.We" -> "components. We"
    kept, seen = [], set()
    for sentence in _SENTENCE.split(text):
        key = re.sub(r"\W+", " ", sentence.lower()).strip()
        if key and key in seen:
            continue
        seen.add(key)
        kept.append(sentence)
    return " ".join(kept)


def is_exit_command(text: str) -> bool:
    words = set(text.lower().replace(".", " ").replace("!", " ").split())
    return bool(words & EXIT_WORDS) or text.lower().strip() in {"stop", "stop echo"}


def is_affirmative(text: str | None) -> bool:
    """True only for a clear yes. Any negative word wins, so "no, don't" is never a yes."""
    if not text:
        return False
    words = set(text.lower().replace(",", " ").replace(".", " ").split())
    return bool(words & YES_WORDS) and not (words & NO_WORDS)


def is_negative(text: str | None) -> bool:
    """A clear no ("no", "don't", "cancel")."""
    words = set((text or "").lower().replace(",", " ").replace(".", " ").split())
    return bool(words & NO_WORDS)


class Assistant:
    def __init__(
        self,
        name: str,
        ears: InputChannel,
        mouth: OutputChannel,
        brain: Brain,
        conversation: Conversation,
        notices: ServiceNotices | None = None,
        episodes=None,
    ) -> None:
        self.name = name
        self.ears = ears
        self.mouth = mouth
        self.brain = brain
        self.conversation = conversation
        self.notices = notices
        self.episodes = episodes  # past-conversation memory (optional)

    def ask_yes_no(self, question: str) -> bool:
        """Used by the safety policy to confirm risky actions."""
        replied = getattr(self.ears, "replied", None)
        for attempt in range(2):
            self.mouth.say(question if attempt == 0 else "Sorry, I didn't catch that. "
                                                         "Yes or no?")
            if replied is not None:
                replied()  # a plain "yes" counts: no need to say "Echo, yes"
            answer = self.ears.hear()
            log.info("yes/no answer heard: %r", (answer or "")[:80])
            if is_affirmative(answer):
                return True
            if is_negative(answer):
                return False
        return False   # still unclear: never a yes

    @property
    def can_sleep(self) -> bool:
        return bool(getattr(self.ears, "can_sleep", False))

    def run(self) -> None:
        try:
            self._loop()
        finally:
            self._close_session()

    def _close_session(self) -> None:
        if self.episodes is None:
            return
        try:
            self.episodes.end()
        except Exception:  # saving memory must never crash shutdown
            log.exception("could not save the conversation summary")

    def _loop(self) -> None:
        if getattr(self.ears, "asleep", False):
            log.info("ready and asleep: waiting for %r (checked on this PC)", WAKE_PHRASE)
            print(f"({self.name} is asleep. Say \"{WAKE_PHRASE}\" or press the hotkey.)")
        else:
            self.mouth.say(f"{greeting()}. {self.name} is online. How can I help you?")
        while True:
            try:
                text = self.ears.hear()
                if not self.handle(text):
                    break
            except KeyboardInterrupt:
                self.mouth.say("Goodbye.")
                break
            except EchoError as exc:
                self.speak_notices()
                self.mouth.say(str(exc))

    def handle(self, text: str | None) -> bool:
        """Process one utterance. Returns False when Echo should shut down."""
        if text is None:          # silence: keep listening quietly
            return True
        if not text:
            self.mouth.say("Sorry, I didn't catch that.")
            return True
        if self.can_sleep:
            if is_quit_command(text):
                self.mouth.say("Shutting down. Goodbye.")
                return False
            if is_sleep_command(text) or is_exit_command(text):
                self.mouth.say(f"Going offline. Say {WAKE_PHRASE.lower()} when you need me.")
                self.ears.sleep()
                self._close_session()  # save this conversation; the next one starts fresh
                self.conversation.clear()
                return True
        elif is_exit_command(text):
            self.mouth.say("Goodbye. Shutting down.")
            return False

        self.conversation.add_user(text)
        try:
            reply = self.brain.respond(self.conversation)
        except EchoError as exc:
            reply = str(exc)
        except Exception:
            log.exception("brain crashed")
            reply = "Something went wrong while I was thinking."
        reply = clean_for_speech(reply) or "I'm not sure what to say."
        self.conversation.add_assistant(reply)
        if self.episodes is not None:
            try:
                self.episodes.add_turn("user", text)
                self.episodes.add_turn("assistant", reply)
            except Exception:
                log.exception("could not record the conversation turn")
        self.speak_notices()
        self.mouth.say(reply)
        replied = getattr(self.ears, "replied", None)
        if replied is not None:
            replied()  # allow a follow-up without the wake word
        return True

    def speak_notices(self) -> None:
        """Say any pending service notices (rate limits, quota, key or network problems)."""
        if self.notices is not None:
            for message in self.notices.drain():
                self.mouth.say(message)
