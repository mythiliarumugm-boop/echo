"""The main loop: hear -> think -> speak."""

from __future__ import annotations

import datetime
import logging

from echo.brain.base import Brain
from echo.channels.base import InputChannel, OutputChannel
from echo.core.conversation import Conversation
from echo.core.notices import ServiceNotices
from echo.errors import EchoError

log = logging.getLogger(__name__)

EXIT_WORDS = {"bye", "goodbye", "exit", "quit", "shutdown"}
YES_WORDS = {"yes", "yeah", "yep", "sure", "ok", "okay", "confirm", "proceed"}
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
    "–": "-", "—": " - ",  # dashes
    "*": "", "#": "", "`": "",  # markdown the model shouldn't have sent
})


def clean_for_speech(text: str) -> str:
    """Normalise LLM output into plain text that consoles and TTS voices handle well."""
    return " ".join(text.translate(_SPEECH_CLEANUP).split())


def is_exit_command(text: str) -> bool:
    words = set(text.lower().replace(".", " ").replace("!", " ").split())
    return bool(words & EXIT_WORDS) or text.lower().strip() in {"stop", "stop echo"}


def is_affirmative(text: str | None) -> bool:
    """True only for a clear yes. Any negative word wins, so "no, don't" is never a yes."""
    if not text:
        return False
    words = set(text.lower().replace(",", " ").replace(".", " ").split())
    return bool(words & YES_WORDS) and not (words & NO_WORDS)


class Assistant:
    def __init__(
        self,
        name: str,
        ears: InputChannel,
        mouth: OutputChannel,
        brain: Brain,
        conversation: Conversation,
        notices: ServiceNotices | None = None,
    ) -> None:
        self.name = name
        self.ears = ears
        self.mouth = mouth
        self.brain = brain
        self.conversation = conversation
        self.notices = notices

    def ask_yes_no(self, question: str) -> bool:
        """Used by the safety policy to confirm risky actions."""
        self.mouth.say(question)
        return is_affirmative(self.ears.hear())

    def run(self) -> None:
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
        if is_exit_command(text):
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
        self.speak_notices()
        self.mouth.say(reply)
        return True

    def speak_notices(self) -> None:
        """Say any pending service notices (rate limits, quota, key or network problems)."""
        if self.notices is not None:
            for message in self.notices.drain():
                self.mouth.say(message)
