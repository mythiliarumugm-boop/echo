from __future__ import annotations

import pytest

from echo.channels.voice import VoiceInput, join_clips
from echo.speech.audio import AudioClip
from echo.speech.turn import looks_unfinished


# Real Whisper outputs measured on 2026-11-07 (Groq and local) for speech cut mid-sentence.
@pytest.mark.parametrize(
    "text",
    [
        "Remind me to call Arjun and...",
        "Tell me about the history of...",
        "I need to buy milk, eggs, and um...",
        "Can you explain why recursion is?",
        "What I really want to know is.",
        "So my question is about.",
        "So my question is about",
        "I was thinking,",
    ],
)
def test_unfinished(text):
    assert looks_unfinished(text)


@pytest.mark.parametrize(
    "text",
    ["What time is it?", "Tell me about black holes.", "Remind me to call Arjun tomorrow.",
     "Open Notepad.", "goodbye", "yes", ""],
)
def test_finished(text):
    assert not looks_unfinished(text)


class FakeRecorder:
    def __init__(self, clips):
        self.clips = list(clips)
        self.calls = []

    def record(self, max_wait=None, flush=True):
        self.calls.append((max_wait, flush))
        return self.clips.pop(0) if self.clips else None


class JoinAwareSTT:
    """Returns the text for however many parts were joined (by audio length)."""

    def __init__(self, texts):
        self.texts = texts

    def transcribe(self, clip):
        parts = clip.data.count(b"P")  # each fake part is one b"P"
        return self.texts[parts - 1]


def part():
    return AudioClip(b"P", 16000, 1)


def test_waits_for_the_rest_of_an_unfinished_sentence():
    rec = FakeRecorder([part(), part()])
    stt = JoinAwareSTT(["Remind me to call Arjun and...",
                        "Remind me to call Arjun and tell him about the meeting."])
    assert VoiceInput(rec, stt, continuation_wait=4.0).hear() == (
        "Remind me to call Arjun and tell him about the meeting.")
    assert rec.calls == [(None, True), (4.0, False)]  # second listen keeps the audio buffer


def test_finished_sentence_answers_immediately():
    rec = FakeRecorder([part(), part()])
    assert VoiceInput(rec, JoinAwareSTT(["What time is it?"])).hear() == "What time is it?"
    assert rec.calls == [(None, True)]


def test_gives_up_after_wait_with_what_was_said():
    rec = FakeRecorder([part()])  # nothing more comes
    assert VoiceInput(rec, JoinAwareSTT(["So my question is about."])).hear() == (
        "So my question is about.")
    assert len(rec.calls) == 2


def test_max_continuations_limit():
    rec = FakeRecorder([part()] * 10)
    stt = JoinAwareSTT(["and..."] * 10)
    VoiceInput(rec, stt, max_continuations=2).hear()
    assert len(rec.calls) == 3


def test_disabled_with_zero_wait():
    rec = FakeRecorder([part(), part()])
    VoiceInput(rec, JoinAwareSTT(["call Arjun and..."]), continuation_wait=0).hear()
    assert len(rec.calls) == 1


def test_join_clips_inserts_short_gap():
    a, b = AudioClip(b"\x01\x00", 16000), AudioClip(b"\x02\x00", 16000)
    joined = join_clips(a, b)
    assert joined.data.startswith(b"\x01\x00") and joined.data.endswith(b"\x02\x00")
    assert len(joined.data) == 4 + int(16000 * 0.3) * 2
