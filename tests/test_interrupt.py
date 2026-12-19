"""Cutting Echo off by voice, and asking again when a yes/no isn't clear."""

from __future__ import annotations

import threading

from echo.core.orchestrator import Assistant, is_negative
from echo.speech.audio import AudioClip
from echo.speech.interrupt import Interrupter, wants_to_interrupt

SPEAKING = "Union find keeps disjoint sets. Echo can explain path compression next."
OTHER = "Weighted quick union links the smaller tree under the larger one."


def test_stop_words_said_over_echo_interrupt():
    # Each slice holds Echo's own words too: only the user's extra words count.
    for heard in ("Stop.", "union find keeps, stop", "keeps disjoint sets wait",
                  "enough", "hold on"):
        assert wants_to_interrupt(heard, SPEAKING), heard
    assert wants_to_interrupt("Echo, stop", OTHER)
    assert wants_to_interrupt("the smaller tree Echo", OTHER)


def test_echo_hearing_itself_does_not():
    assert not wants_to_interrupt("Union find keeps disjoint sets.", SPEAKING)
    assert not wants_to_interrupt("Echo can explain", SPEAKING)   # "echo" is Echo's own word
    assert not wants_to_interrupt("so what I was thinking is maybe later", SPEAKING)
    assert not wants_to_interrupt("", SPEAKING)


def clip(seconds: float, byte: bytes = b"\0\0") -> AudioClip:
    return AudioClip(byte * int(16000 * seconds), 16000)


class FakeRecorder:
    def __init__(self, clips):
        self.clips = list(clips)
        self.flushes: list[bool] = []

    def window(self, seconds, flush=False):
        self.flushes.append(flush)
        return self.clips.pop(0) if self.clips else None


class FakeSTT:
    def __init__(self, texts):
        self.texts = list(texts)
        self.lengths: list[float] = []

    def transcribe(self, clip):
        self.lengths.append(len(clip.data) / 32000)
        return self.texts.pop(0) if self.texts else ""


def speak_until_stopped(recorder, stt):
    stopped = threading.Event()

    def say(text):
        stopped.wait(2)   # "speaking" until stopped (or 2 s)

    interrupter = Interrupter(recorder, stt, stopped.set, slice_seconds=0.01)
    interrupter.wrap(say)(SPEAKING)
    return interrupter, stopped


def test_saying_stop_cuts_echo_off():
    recorder = FakeRecorder([clip(2), clip(2)])
    stt = FakeSTT(["Union find keeps", "disjoint sets stop"])
    interrupter, stopped = speak_until_stopped(recorder, stt)
    assert stopped.is_set() and interrupter.interrupted
    assert recorder.flushes[:2] == [True, False]
    assert stt.lengths == [2.0, 3.0]   # the second check includes 1 s of the first slice


def test_echos_own_voice_never_stops_it():
    stt = FakeSTT(["Union find keeps disjoint", "sets. Echo can explain"])
    interrupter, stopped = speak_until_stopped(FakeRecorder([clip(2), clip(2)]), stt)
    assert not stopped.is_set() and not interrupter.interrupted


def make_recorder(frames):
    import queue as q

    from echo.speech import recorder as rec

    r = rec.SileroRecorder.__new__(rec.SileroRecorder)
    r._queue = q.Queue()
    for f in frames:
        r._queue.put(f)
    r.stale, r._silent_since, r.on_frame = True, None, None
    r.reopened = 0
    r._reopen = lambda: setattr(r, "reopened", r.reopened + 1)
    return r


def test_audio_is_kept_unless_echo_spoke():
    import numpy as np

    r = make_recorder([np.zeros(512, dtype=np.int16)] * 3)
    r.stale = False
    r._flush = lambda: (_ for _ in ()).throw(AssertionError("must not flush"))
    assert r.window(0.01) is not None   # the user's words are still there
    r2 = make_recorder([np.zeros(512, dtype=np.int16)] * 3)
    flushed = []
    r2._flush = lambda: flushed.append(True)
    r2.vad = type("V", (), {"reset": lambda self: None, "__call__": lambda self, f: 0.0})()
    r2.config = type("C", (), {"vad_threshold": 0.5, "pre_roll": 0.5, "silence_after": 0.7,
                               "min_speech": 0.25, "max_length": 15, "max_wait": 0.01})()
    r2.record(max_wait=0.01, announce=False)
    assert flushed == [True] and r2.stale is False


def test_a_silent_microphone_is_reopened(monkeypatch):
    from echo.speech import recorder as rec

    r = make_recorder([])
    clock = iter([0.0, 1.0, 3.5])
    monkeypatch.setattr(rec.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(r._queue, "get", lambda timeout: (_ for _ in ()).throw(rec.queue.Empty()))
    for _ in range(3):
        assert r._get_frame() is None
    assert r.reopened == 1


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


# -- echo cancellation -----------------------------------------------------------------
def test_echo_canceller_removes_echos_voice():
    import numpy as np
    import pytest

    pytest.importorskip("livekit")
    from echo.speech.aec import EchoCanceller

    rng = np.random.default_rng(1)
    t = np.arange(16000 * 4) / 16000
    # broadband, speech-like: noise with a syllable-rate loudness envelope
    voice = (rng.normal(0, 3000, len(t)) * (1 + np.sin(2 * np.pi * 4 * t))).astype(np.int16)
    canceller = EchoCanceller()
    canceller.start()
    out = []
    for i in range(0, len(voice) - 320, 320):        # 20 ms chunks, like the speakers
        canceller.played(voice[i:i + 320].reshape(-1, 1), 16000)
        mic = np.roll(voice, 480)[i:i + 320] * 0.8 + rng.normal(0, 50, 320)   # 30 ms later
        out.append(canceller.clean(mic.astype(np.int16)))
    cleaned = np.concatenate(out)
    last = slice(-16000, None)   # after it has adapted
    assert np.abs(cleaned[last]).mean() < 0.2 * np.abs(voice[last] * 0.8).mean()


def test_played_audio_is_resampled_to_16k():
    import numpy as np
    import pytest

    pytest.importorskip("livekit")
    from echo.speech.aec import EchoCanceller

    canceller = EchoCanceller()
    canceller.played(np.ones((441, 2), dtype=np.int16), 22050)   # 20 ms of stereo 22 kHz
    assert len(canceller._reference) == 320


def test_interrupter_cleans_audio_when_it_has_a_canceller():
    calls = []

    class Canceller:
        def start(self):
            calls.append("start")

        def clean(self, frame):
            return frame

    class Recorder(FakeRecorder):
        def window(self, seconds, flush=False, process=None):
            calls.append(process is not None)
            return super().window(seconds, flush)

    stopped = threading.Event()
    interrupter = Interrupter(Recorder([clip(2)]), FakeSTT(["Echo stop"]), stopped.set,
                              slice_seconds=0.01, canceller=Canceller())
    interrupter.wrap(lambda text: stopped.wait(2))(SPEAKING)
    assert calls[:2] == ["start", True] and interrupter.interrupted


def test_each_microphone_frame_reaches_the_orb_hook():
    import numpy as np

    r = make_recorder([np.full(512, 1000, dtype=np.int16)] * 2)
    seen = []
    r.on_frame = lambda frame: seen.append(int(frame[0]))
    r.window(0.01)
    assert seen and seen[0] == 1000
