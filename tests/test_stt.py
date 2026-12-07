from __future__ import annotations

import dataclasses
import wave
from io import BytesIO
from types import SimpleNamespace

import numpy as np
import pytest

from echo.app import build_stt, build_stt_engine
from echo.config import Settings, STTConfig
from echo.errors import ConfigError, SpeechServiceError
from echo.speech.audio import AudioClip
from echo.speech.stt.audio_utils import clip_to_float32, clip_to_wav_bytes
from echo.speech.stt.fallback import FallbackSpeechToText
from echo.speech.stt.guard import is_phantom, vocabulary_prompt
from echo.speech.stt.local_whisper import LocalWhisperSpeechToText
from echo.speech.stt.whisper_api import WhisperAPISpeechToText

CLIP = AudioClip(np.array([0, 1000, -1000, 32767], dtype=np.int16).tobytes(), 16000)


# --- guard -------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("text", "probs", "phantom"),
    [
        ("Thank you.", [0.9], True),            # classic silence hallucination
        ("Thank you.", [0.05], False),          # the user really said it
        ("Open YouTube", [0.9], False),         # real content is never dropped
        ("", [], True),
        ("  ...  ", [0.1], True),
    ],
)
def test_is_phantom(text, probs, phantom):
    assert is_phantom(text, probs) is phantom


def test_vocabulary_prompt():
    assert vocabulary_prompt(("Echo", " Priya ", "")) == "Echo, Priya."
    assert vocabulary_prompt(()) is None


# --- audio utils -------------------------------------------------------------------

def test_wav_bytes_roundtrip():
    with wave.open(BytesIO(clip_to_wav_bytes(CLIP))) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
        assert w.readframes(4) == CLIP.data


def test_float32_conversion_and_resample():
    audio = clip_to_float32(CLIP)
    assert audio.dtype == np.float32 and audio.max() <= 1.0
    assert audio[1] == pytest.approx(1000 / 32768)
    doubled = clip_to_float32(AudioClip(CLIP.data, 8000))
    assert len(doubled) == 8


# --- Groq / OpenAI-compatible Whisper ---------------------------------------------

class FakeAudioClient:
    def __init__(self, result=None, error=None):
        self.calls = []
        self.result, self.error = result, error
        self.audio = SimpleNamespace(transcriptions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.result


def test_whisper_api_sends_prompt_and_language():
    result = SimpleNamespace(text=" Echo, open Paint. ", segments=[{"no_speech_prob": 0.01}])
    client = FakeAudioClient(result)
    stt = WhisperAPISpeechToText("k", language="en-US", prompt="Echo.", client=client)
    assert stt.transcribe(CLIP) == "Echo, open Paint."
    call = client.calls[0]
    assert call["language"] == "en" and call["prompt"] == "Echo."
    assert call["model"] == "whisper-large-v3-turbo"
    assert call["file"][1].startswith(b"RIFF")


def test_whisper_api_drops_phantoms():
    result = SimpleNamespace(text="Thank you.", segments=[{"no_speech_prob": 0.95}])
    client = FakeAudioClient(result)
    assert WhisperAPISpeechToText("k", client=client).transcribe(CLIP) == ""


def test_whisper_api_errors_become_speech_service_error():
    stt = WhisperAPISpeechToText("k", client=FakeAudioClient(error=RuntimeError("429")))
    with pytest.raises(SpeechServiceError):
        stt.transcribe(CLIP)


# --- local Whisper -----------------------------------------------------------------

class FakeWhisperModel:
    def __init__(self, segments):
        self.segments = segments
        self.kwargs = None

    def transcribe(self, audio, **kwargs):
        self.kwargs = kwargs
        return iter(self.segments), None


def test_local_whisper_joins_segments():
    model = FakeWhisperModel([SimpleNamespace(text=" Open ", no_speech_prob=0.1),
                              SimpleNamespace(text="YouTube.", no_speech_prob=0.1)])
    stt = LocalWhisperSpeechToText("unused", language="en-US", prompt="Echo.", model=model)
    assert stt.transcribe(CLIP) == "Open YouTube."
    assert model.kwargs["initial_prompt"] == "Echo." and model.kwargs["language"] == "en"


def test_local_whisper_missing_model_folder(tmp_path):
    with pytest.raises(FileNotFoundError):
        LocalWhisperSpeechToText(tmp_path)


# --- fallback ----------------------------------------------------------------------

class Engine:
    def __init__(self, result=None, fail=False):
        self.result, self.fail, self.calls = result, fail, 0

    def transcribe(self, clip):
        self.calls += 1
        if self.fail:
            raise SpeechServiceError("down")
        return self.result


def test_fallback_uses_next_engine_on_failure():
    first, second = Engine(fail=True), Engine("hello")
    assert FallbackSpeechToText([("a", first), ("b", second)]).transcribe(CLIP) == "hello"
    assert first.calls == second.calls == 1


def test_fallback_does_not_skip_on_empty_result():
    # "" means "heard nothing intelligible" - not an outage, so don't burn another engine.
    first, second = Engine(""), Engine("hello")
    assert FallbackSpeechToText([("a", first), ("b", second)]).transcribe(CLIP) == ""
    assert second.calls == 0


def test_fallback_all_down():
    with pytest.raises(SpeechServiceError):
        FallbackSpeechToText([("a", Engine(fail=True))]).transcribe(CLIP)


# --- wiring ------------------------------------------------------------------------

def settings(**stt) -> Settings:
    return dataclasses.replace(Settings(), stt=STTConfig(**stt))


def test_groq_skipped_without_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert build_stt_engine("groq", settings()) is None


def test_local_skipped_without_model(tmp_path):
    assert build_stt_engine("local", settings(local_model_path=str(tmp_path))) is None


def test_build_stt_order_and_skips(monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    stt = build_stt(settings(providers=("groq", "local", "google"), local_model_path=str(tmp_path)))
    assert isinstance(stt, FallbackSpeechToText) and stt.names == ["groq", "google"]


def test_build_stt_nothing_available(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(ConfigError):
        build_stt(settings(providers=("groq",)))


def test_unknown_provider():
    with pytest.raises(ConfigError):
        build_stt_engine("siri", settings())


def test_local_whisper_loads_lazily_and_load_failure_is_a_service_error(tmp_path, monkeypatch):
    (tmp_path / "model.bin").write_bytes(b"x")
    stt = LocalWhisperSpeechToText(tmp_path)
    assert stt.model is None                      # nothing loaded at startup

    def boom(*a, **k):
        raise RuntimeError("mkl_malloc: failed to allocate memory")

    import sys

    # A stand-in module: CI doesn't install the optional faster-whisper package.
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=boom))
    with pytest.raises(SpeechServiceError):       # fallback chain moves on to the next engine
        stt.transcribe(CLIP)


def test_a_broken_engine_never_stops_startup(monkeypatch):
    import echo.app as app

    real = app.build_stt_engine

    def flaky(name, *a, **k):
        if name == "local":
            raise RuntimeError("mkl_malloc: failed to allocate memory")
        return real(name, *a, **k)

    monkeypatch.setattr(app, "build_stt_engine", flaky)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    stt = build_stt(settings(providers=("groq", "local", "google")))
    assert stt.names == ["google"]
