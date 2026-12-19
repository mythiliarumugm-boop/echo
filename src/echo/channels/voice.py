"""Microphone in, speakers out."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

from echo.speech.audio import AudioClip
from echo.speech.stt.base import SpeechToText
from echo.speech.tts.base import TextToSpeech
from echo.speech.turn import looks_unfinished
from echo.speech.wake import DEFAULT_WAKE_WORDS, strip_wake_word
from echo.speech.wake_phrase import is_sleep_command

log = logging.getLogger(__name__)

GAP_SECONDS = 0.3  # silence inserted between joined parts so words don't run together


def join_clips(first: AudioClip, second: AudioClip) -> AudioClip:
    gap = b"\x00" * int(first.sample_rate * GAP_SECONDS) * first.sample_width
    return AudioClip(first.data + gap + second.data, first.sample_rate, first.sample_width)


LISTEN_MODES = ("always", "wake_word", "hotkey", "both")


class VoiceInput:
    """Mic -> text, deciding whether speech is meant for Echo.

    mode "always":    every sentence is for Echo (the v0.2 behaviour)
    mode "wake_word": only sentences starting with "Echo, ..." - or any sentence within
                      `follow_up_seconds` after Echo's last reply
    mode "hotkey":    only the sentence after the push-to-talk hotkey (or a follow-up)
    mode "both":      wake word OR hotkey

    Sleep (when an offline `wake_listener` is given): while asleep, sentences are checked
    ON THIS PC for "Hey Echo, come online" and otherwise thrown away - nothing is sent
    to the online speech service. The hotkey also wakes Echo. After `idle_seconds`
    without a request, Echo goes back to sleep by itself.
    """

    def __init__(self, recorder, stt: SpeechToText, continuation_wait: float = 4.0,
                 max_continuations: int = 3, mode: str = "always",
                 wake_words: tuple[str, ...] = DEFAULT_WAKE_WORDS,
                 follow_up_seconds: float = 8.0,
                 say: Callable[[str], None] | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 wake_listener=None, start_asleep: bool = False,
                 idle_seconds: float = 600.0,
                 greeting: Callable[[], str] | None = None) -> None:
        if mode not in LISTEN_MODES:
            raise ValueError(f"[listen].mode must be one of {LISTEN_MODES}")
        self.recorder = recorder
        self.stt = stt
        self.continuation_wait = continuation_wait
        self.max_continuations = max_continuations
        self.mode = mode
        self.wake_words = wake_words
        self.follow_up_seconds = follow_up_seconds
        self.say = say
        self.clock = clock
        self._armed = threading.Event()        # set by the push-to-talk hotkey
        self._awake_until = float("-inf")      # follow-up window after Echo's replies
        self.wake_listener = wake_listener     # offline "Hey Echo, come online" check
        self.idle_seconds = idle_seconds
        self.greeting = greeting or (lambda: "Echo is online. How can I help?")
        self.asleep = bool(start_asleep and self.can_sleep)
        self._last_active = clock()

    @property
    def can_sleep(self) -> bool:
        """Sleeping needs the offline wake check (and makes no sense in 'always' mode)."""
        return self.wake_listener is not None and self.mode != "always"

    def sleep(self) -> None:
        if self.can_sleep:
            self.asleep = True
            self._armed.clear()
            self._awake_until = float("-inf")
            log.info("asleep: listening only for the wake phrase, on this PC")

    def _wake(self, greet: bool = True) -> None:
        self.asleep = False
        self._last_active = self.clock()
        log.info("woke up")
        if greet and self.say is not None:
            self.say(self.greeting())
        self.replied()  # the first request doesn't need "Echo"

    # -- signals from outside ------------------------------------------------------------
    def arm(self) -> None:
        """Push-to-talk: the next sentence is for Echo, no wake word needed."""
        self._armed.set()

    def replied(self) -> None:
        """Echo just answered: allow a follow-up without the wake word for a few seconds."""
        self._awake_until = self.clock() + self.follow_up_seconds
        self._last_active = self.clock()

    # -- listening -----------------------------------------------------------------------
    def _transcribe(self, clip: AudioClip | None = None) -> str | None:
        clip = clip if clip is not None else self.recorder.record()
        if clip is None:
            return None
        text = self.stt.transcribe(clip).strip()
        # Paused mid-sentence ("call Arjun and...")? Keep listening instead of answering.
        for _ in range(self.max_continuations):
            if self.continuation_wait <= 0 or not looks_unfinished(text):
                break
            print("(still listening...)")
            more = self.recorder.record(max_wait=self.continuation_wait, flush=False)
            if more is None:
                break  # they really were done
            clip = join_clips(clip, more)
            text = self.stt.transcribe(clip).strip()  # whole sentence, for better accuracy
            log.info("joined a continued sentence: %r", text)
        return text

    def _hear_asleep(self, clip: AudioClip | None = None) -> str | None:
        """Asleep: only the wake phrase (checked offline) or the hotkey gets through."""
        clip = clip if clip is not None else self.recorder.record()
        if clip is None:
            return None
        if self._armed.is_set():  # hotkey while asleep: wake, and this sentence is for Echo
            self._wake(greet=False)
            return self._hear_awake(clip)
        if self.wake_listener.heard(clip):
            self._wake()
        return None  # anything else: dropped, never sent anywhere

    def hear(self) -> str | None:
        if self.asleep:
            return self._hear_asleep()
        clip = self.recorder.record()
        if clip is None:
            return None
        quiet_for = self.clock() - self._last_active
        if (self.can_sleep and quiet_for > self.idle_seconds and not self._armed.is_set()
                and self.clock() > self._awake_until):
            # Nobody has talked to Echo for a while: sleep BEFORE this sentence goes online.
            self.sleep()
            if self.say is not None:
                self.say("I'm going offline. Say hey Echo, come online when you need me.")
            return self._hear_asleep(clip)
        return self._hear_awake(clip)

    def _hear_awake(self, clip: AudioClip) -> str | None:
        if (self.mode == "hotkey" and not self._armed.is_set()
                and self.clock() > self._awake_until):
            return None  # push-to-talk only: without the key, nothing is sent anywhere
        text = self._transcribe(clip)
        if not text:
            return text
        if self.mode == "always":
            print(f"You: {text}")
            return text

        armed = self._armed.is_set()
        following_up = self.clock() <= self._awake_until
        addressed, rest = strip_wake_word(text, self.wake_words)
        uses_wake = self.mode in ("wake_word", "both")
        uses_hotkey = self.mode in ("hotkey", "both")

        if (uses_hotkey and armed) or following_up:
            self._armed.clear()
            request = rest if addressed else text
        elif uses_wake and addressed:
            request = rest
        elif self.can_sleep and is_sleep_command(text):
            # "Goodbye" / "go offline" works without "Echo" first: going to sleep is
            # harmless, even if someone nearby said it.
            request = text
        else:
            log.debug("not addressed to Echo, ignored: %r", text)
            return None  # someone talking nearby: stay quiet

        self._last_active = self.clock()
        if not request:  # just "Echo": answer, then take the next sentence as the request
            if self.say is not None:
                self.say("Yes?")
            self.replied()
            return None
        print(f"You: {request}")
        return request


class VoiceOutput:
    def __init__(self, tts: TextToSpeech, assistant_name: str = "Echo",
                 on_spoken: Callable[[], None] | None = None) -> None:
        self.tts = tts
        self.name = assistant_name
        self.on_spoken = on_spoken   # e.g. tell the recorder its buffer holds Echo's voice

    def say(self, text: str) -> None:
        print(f"{self.name}: {text}")
        try:
            self.tts.speak(text)
        finally:
            if self.on_spoken is not None:
                self.on_spoken()

    def stop(self) -> None:
        """Stop talking now (hotkey). Only voices that support it (SAPI) can be cut off."""
        stop = getattr(self.tts, "stop", None)
        if stop is not None:
            stop()
