"""Offline Whisper on the CPU via faster-whisper (CTranslate2, int8)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from echo.errors import SpeechServiceError
from echo.speech.audio import AudioClip
from echo.speech.stt.audio_utils import clip_to_float32
from echo.speech.stt.guard import is_phantom

log = logging.getLogger(__name__)


class LocalWhisperSpeechToText:
    name = "local"
    service = "offline speech engine"
    as_backup = "my offline speech engine"

    def __init__(
        self,
        model_path: str | Path,
        language: str = "en",
        prompt: str | Callable[[], str | None] | None = None,
        threads: int = 8,
        model: Any | None = None,
    ) -> None:
        if model is None:
            path = Path(model_path)
            if not (path / "model.bin").exists():
                raise FileNotFoundError(f"No Whisper model at {path}")
            from faster_whisper import WhisperModel

            # Loaded once at startup (~3 s) so the first reply isn't slow.
            model = WhisperModel(str(path), device="cpu", compute_type="int8", cpu_threads=threads)
        self.model = model
        self.language = language.split("-")[0]
        self.prompt = prompt

    def current_prompt(self) -> str | None:
        """The prompt may be fixed text or a provider rebuilt every turn (names from facts)."""
        return self.prompt() if callable(self.prompt) else self.prompt

    def transcribe(self, clip: AudioClip) -> str:
        try:
            segments, _info = self.model.transcribe(
                clip_to_float32(clip),
                language=self.language,
                beam_size=1,
                temperature=0.0,
                vad_filter=False,  # Echo's recorder already trims silence
                initial_prompt=self.current_prompt(),
                condition_on_previous_text=False,
            )
            segments = list(segments)
        except Exception as exc:
            log.info("local Whisper failed: %s", exc)  # notices layer warns the user
            raise SpeechServiceError("The offline speech engine failed.") from exc

        text = " ".join(s.text.strip() for s in segments).strip()
        probs = [float(getattr(s, "no_speech_prob", 0.0)) for s in segments]
        return "" if is_phantom(text, probs) else text
