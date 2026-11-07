from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from echo.knowledge.vocabulary import VocabularyProvider, proper_nouns
from echo.speech.audio import AudioClip
from echo.speech.stt.local_whisper import LocalWhisperSpeechToText
from echo.speech.stt.whisper_api import WhisperAPISpeechToText
from tests.test_stt import FakeAudioClient, FakeWhisperModel

CLIP = AudioClip(np.zeros(160, dtype=np.int16).tobytes(), 16000)


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("The user's friend Arjun Venkataraman lives in Chennai.",
         ["Arjun Venkataraman", "Chennai"]),
        ("The user's sister Priya's birthday is on 3 June.", ["Priya"]),
        ("The user drives a Honda City to Infosys on Monday.", ["Honda City", "Infosys"]),
        ("The user likes filter coffee.", []),
        ("Dr. Meena Rao runs the clinic.", ["Meena Rao"]),
    ],
)
def test_proper_nouns(text, names):
    assert proper_nouns(text) == names


def test_provider_merges_static_and_facts_deduped_and_capped():
    facts = ["The user's friend Arjun Venkataraman lives in Chennai.",
             "Arjun Venkataraman works at Infosys.", "The user's sister is Priya."]
    v = VocabularyProvider(["Echo"], lambda: facts, max_words=5)
    assert v.words() == ["Echo", "Arjun Venkataraman", "Chennai", "Infosys"]  # 5 words max
    assert v.prompt() == "Echo, Arjun Venkataraman, Chennai, Infosys."


def test_provider_picks_up_new_facts_immediately():
    facts: list[str] = []
    v = VocabularyProvider(["Echo"], lambda: facts)
    assert v.prompt() == "Echo."
    facts.insert(0, "The user's manager is Kavya Raghunathan.")
    assert v.prompt() == "Echo, Kavya Raghunathan."


def test_provider_survives_broken_fact_source():
    def broken():
        raise RuntimeError("db locked")

    assert VocabularyProvider(["Echo"], broken).words() == ["Echo"]


def test_groq_engine_uses_live_prompt():
    client = FakeAudioClient(SimpleNamespace(text="Call Arjun.", segments=[]))
    names = ["Echo."]
    stt = WhisperAPISpeechToText("k", client=client, prompt=lambda: names[0])
    stt.transcribe(CLIP)
    names[0] = "Echo, Arjun."
    stt.transcribe(CLIP)
    assert [c["prompt"] for c in client.calls] == ["Echo.", "Echo, Arjun."]


def test_local_engine_uses_live_prompt():
    model = FakeWhisperModel([SimpleNamespace(text="hi", no_speech_prob=0.0)])
    stt = LocalWhisperSpeechToText("x", model=model, prompt=lambda: "Echo, Priya.")
    stt.transcribe(CLIP)
    assert model.kwargs["initial_prompt"] == "Echo, Priya."


def _context_with_facts(*texts):
    return SimpleNamespace(facts=SimpleNamespace(
        all=lambda: [SimpleNamespace(text=t) for t in texts]))


def test_names_from_facts_are_off_by_default():
    import dataclasses

    from echo.app import build_vocabulary
    from echo.config import Settings, STTConfig

    ctx = _context_with_facts("The user's manager is Kavya Raghunathan.")
    off = build_vocabulary(Settings(), ctx)
    assert off.prompt() == "Echo."                       # default: names are NOT used
    on = build_vocabulary(
        dataclasses.replace(Settings(), stt=STTConfig(learn_names_from_facts=True)), ctx)
    assert on.prompt() == "Echo, Kavya Raghunathan."     # opted in
