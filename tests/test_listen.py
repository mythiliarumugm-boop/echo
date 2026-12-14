from __future__ import annotations

import threading

import pytest

from echo.channels.hotkey import parse_hotkey
from echo.channels.voice import VoiceInput, VoiceOutput
from echo.speech.audio import AudioClip
from echo.speech.tts.sapi_tts import SVSF_PURGE, SapiTextToSpeech
from echo.speech.wake import strip_wake_word


@pytest.mark.parametrize(
    ("text", "addressed", "rest"),
    [
        ("Echo, what time is it?", True, "what time is it?"),
        ("Hey Echo, open YouTube.", True, "open YouTube."),
        ("OK Echo next song", True, "next song"),
        ("Eko, turn the volume down.", True, "turn the volume down."),
        ("Echo.", True, ""),
        ("Turn the echo off in the room.", False, "Turn the echo off in the room."),
        ("What time is it?", False, "What time is it?"),
        ("Echoing thoughts", False, "Echoing thoughts"),
    ],
)
def test_strip_wake_word(text, addressed, rest):
    assert strip_wake_word(text) == (addressed, rest)


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class Script:
    """Recorder + STT stand-in: each record() yields the next scripted sentence."""

    def __init__(self, lines):
        self.lines = list(lines)

    def record(self, max_wait=None, flush=True):
        return AudioClip(b"x", 16000) if self.lines else None

    def transcribe(self, clip):
        return self.lines.pop(0)


def ears(lines, mode="both", **kw):
    s = Script(lines)
    said = []
    clock = Clock()
    v = VoiceInput(s, s, continuation_wait=0, mode=mode, say=said.append, clock=clock, **kw)
    return v, said, clock


def test_always_mode_answers_everything():
    v, _, _ = ears(["what time is it"], mode="always")
    assert v.hear() == "what time is it"


def test_wake_word_required_and_stripped():
    v, _, _ = ears(["What time is it?", "Echo, what time is it?"], mode="wake_word")
    assert v.hear() is None                      # background talk ignored
    assert v.hear() == "what time is it?"


def test_follow_up_window_after_a_reply():
    v, _, clock = ears(["and what's the date?", "and tomorrow?"], mode="wake_word")
    v.replied()
    assert v.hear() == "and what's the date?"   # within 8 s: no wake word needed
    clock.t += 30
    assert v.hear() is None                      # window over


def test_hotkey_arms_one_sentence():
    v, _, _ = ears(["open notepad", "open notepad"], mode="hotkey")
    v.arm()
    assert v.hear() == "open notepad"
    assert v.hear() is None                      # only the one sentence after the press


def test_both_mode_accepts_either():
    v, _, _ = ears(["Echo, open paint", "open notepad", "open notepad"], mode="both")
    assert v.hear() == "open paint"
    assert v.hear() is None
    v.arm()
    assert v.hear() == "open notepad"


def test_just_echo_answers_yes_and_listens():
    v, said, _ = ears(["Echo.", "what time is it"], mode="wake_word")
    assert v.hear() is None and said == ["Yes?"]
    assert v.hear() == "what time is it"         # follow-up window opened by "Yes?"


def test_bad_mode_rejected():
    with pytest.raises(ValueError):
        ears([], mode="sometimes")


@pytest.mark.parametrize(
    ("spec", "mods", "vk"),
    [("ctrl+alt+space", 0x0003, 0x20), ("Ctrl+Shift+E", 0x0006, ord("E")),
     ("win+f9", 0x0008, 0x78)],
)
def test_parse_hotkey(spec, mods, vk):
    assert parse_hotkey(spec) == (mods, vk)


@pytest.mark.parametrize("bad", ["space", "ctrl+banana", "hyper+x", ""])
def test_parse_hotkey_rejects(bad):
    with pytest.raises(ValueError):
        parse_hotkey(bad)


class FakeVoice:
    """SAPI SpVoice stand-in: 'speaks' for N wait-steps unless purged."""

    def __init__(self, steps=50):
        self.Rate = 0
        self.steps = steps
        self.calls = []
        self.waits = 0

    def Speak(self, text, flags):
        self.calls.append((text, flags))

    def WaitUntilDone(self, ms):
        import time

        time.sleep(0.002)          # the real call blocks up to `ms` while audio plays
        self.waits += 1
        return self.waits >= self.steps


def test_sapi_speaks_and_maps_rate():
    v = FakeVoice(steps=3)
    tts = SapiTextToSpeech(175, voice=v)
    tts.speak("Hello there")
    assert v.calls == [("Hello there", 1)] and v.Rate == -2 and not tts.speaking


def test_sapi_stop_cuts_speech_short():
    v = FakeVoice(steps=10_000)
    tts = SapiTextToSpeech(175, voice=v)
    threading.Timer(0.05, tts.stop).start()      # the hotkey, from another thread
    tts.speak("a very long answer " * 50)
    assert v.calls[-1] == ("", 1 | SVSF_PURGE) and v.waits < 10_000


def test_voice_output_stop_is_safe_without_support():
    class Plain:
        def speak(self, text):
            pass

    VoiceOutput(Plain()).stop()                  # pyttsx3-style voice: nothing to stop, no error


def test_assistant_opens_follow_up_window_after_replying(executor):
    from echo.brain.rules import RuleBasedBrain
    from echo.core.conversation import Conversation
    from echo.core.orchestrator import Assistant
    from tests.conftest import RecordingOutput

    class Ears:
        def __init__(self):
            self.lines, self.replies = ["what time is it", "bye"], 0

        def hear(self):
            return self.lines.pop(0)

        def replied(self):
            self.replies += 1

    e = Ears()
    Assistant("Echo", e, RecordingOutput(), RuleBasedBrain(executor), Conversation()).run()
    assert e.replies == 1


def test_goodbye_works_without_the_wake_word():
    class Wake:
        def heard(self, clip):
            return False

    v, _, clock = ears(["goodbye", "what's the weather"], mode="both", wake_listener=Wake())
    v.replied()
    clock.t += 30                         # the 8 s follow-up window is over
    assert v.hear() == "goodbye"          # still heard: going to sleep is harmless
    assert v.hear() is None               # other sentences still need "Echo"
