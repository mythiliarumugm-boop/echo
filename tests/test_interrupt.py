"""Cutting Echo off by voice, and asking again when a yes/no isn't clear."""

from __future__ import annotations

import threading

from echo.core.orchestrator import Assistant, is_negative
from echo.speech.audio import AudioClip
from echo.speech.interrupt import Interrupter, wants_to_interrupt

SPEAKING = "Union find keeps disjoint sets. Echo can explain path compression next."


def test_short_stops_interrupt():
    for heard in ("Stop.", "okay stop", "Echo, wait", "hey Echo", "Enough!"):
        assert wants_to_interrupt(heard, SPEAKING), heard


def test_echo_hearing_itself_or_long_talk_does_not():
    assert not wants_to_interrupt("Union find keeps disjoint sets.", SPEAKING)
    assert not wants_to_interrupt("Echo can explain", SPEAKING)   # its own words
    assert not wants_to_interrupt("so what I was thinking is maybe later", SPEAKING)
    assert not wants_to_interrupt("", SPEAKING)


def clip(seconds: float) -> AudioClip:
    return AudioClip(b"\0\0" * int(16000 * seconds), 16000)


class FakeRecorder:
    def __init__(self, clips):
        self.clips = list(clips)
        self.flushes: list[bool] = []

    def record(self, max_wait=None, flush=True, announce=True):
        self.flushes.append(flush)
        return self.clips.pop(0) if self.clips else None


class FakeSTT:
    def __init__(self, texts):
        self.texts = list(texts)

    def transcribe(self, clip):
        return self.texts.pop(0)


def speak_until_stopped(recorder, stt):
    stopped = threading.Event()

    def say(text):
        stopped.wait(2)   # "speaking" until stopped (or 2 s)

    interrupter = Interrupter(recorder, stt, stopped.set, listen_seconds=0.01)
    interrupter.wrap(say)(SPEAKING)
    return interrupter, stopped


def test_saying_stop_cuts_echo_off():
    recorder = FakeRecorder([clip(1), clip(1)])
    interrupter, stopped = speak_until_stopped(recorder, FakeSTT(["Union find keeps", "stop"]))
    assert stopped.is_set() and interrupter.interrupted
    assert recorder.flushes[0] is True and recorder.flushes[1] is False


def test_long_pieces_are_not_even_transcribed():
    stt = FakeSTT([])   # would fail if called
    interrupter, stopped = speak_until_stopped(FakeRecorder([clip(6)]), stt)
    assert not stopped.is_set() and not interrupter.interrupted


class Ears:
    def __init__(self, answers):
        self.answers = list(answers)

    def hear(self):
        return self.answers.pop(0)

    def replied(self):
        pass


class Mouth:
    def __init__(self):
        self.said: list[str] = []

    def say(self, text):
        self.said.append(text)


def ask(answers):
    mouth = Mouth()
    assistant = Assistant.__new__(Assistant)
    assistant.ears, assistant.mouth = Ears(answers), mouth
    return assistant.ask_yes_no("Does your instructor allow recording?"), mouth.said


def test_unclear_reply_is_asked_again():
    ok, said = ask(["the thirty years since 1989", "yes"])
    assert ok and said[1] == "Sorry, I didn't catch that. Yes or no?"


def test_still_unclear_is_never_a_yes():
    ok, said = ask([None, "hmm"])
    assert not ok and len(said) == 2


def test_clear_answers_are_asked_once():
    assert ask(["yes, it's allowed"]) == (True, ["Does your instructor allow recording?"])
    assert ask(["no"])[0] is False and len(ask(["no"])[1]) == 1
    assert is_negative("don't") and not is_negative("sure")
