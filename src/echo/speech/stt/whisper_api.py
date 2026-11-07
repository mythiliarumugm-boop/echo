"""Whisper through an OpenAI-compatible `audio.transcriptions` API (Groq by default)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from echo.core.notices import ServiceNotices, provider_from_url
from echo.errors import SpeechServiceError
from echo.speech.audio import AudioClip
from echo.speech.stt.audio_utils import clip_to_wav_bytes
from echo.speech.stt.guard import is_phantom

log = logging.getLogger(__name__)


def _segment_value(segment: Any, key: str, default: float = 0.0) -> float:
    if isinstance(segment, dict):
        return float(segment.get(key, default))
    return float(getattr(segment, key, default))


class WhisperAPISpeechToText:
    name = "groq"

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.groq.com/openai/v1",
        model: str = "whisper-large-v3-turbo",
        language: str = "en",
        prompt: str | Callable[[], str | None] | None = None,
        timeout: float = 8.0,
        client: Any | None = None,
        notices: ServiceNotices | None = None,
    ) -> None:
        provider = provider_from_url(base_url)
        self.service = f"{provider} speech recognition"
        self.as_backup = f"{provider} speech recognition"
        self.notices = notices
        if client is None:
            from openai import OpenAI

            # No retries: on any failure we want the fallback engine immediately.
            client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=0)
        self.client = client
        self.model = model
        self.language = language.split("-")[0]
        self.prompt = prompt

    def current_prompt(self) -> str | None:
        """The prompt may be fixed text or a provider rebuilt every turn (names from facts)."""
        return self.prompt() if callable(self.prompt) else self.prompt

    def transcribe(self, clip: AudioClip) -> str:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "file": ("speech.wav", clip_to_wav_bytes(clip)),
            "language": self.language,
            "response_format": "verbose_json",
            "temperature": 0.0,
        }
        prompt = self.current_prompt()
        if prompt:
            kwargs["prompt"] = prompt
        try:
            api = self.client.audio.transcriptions
            raw_api = getattr(api, "with_raw_response", None)
            if raw_api is not None and self.notices is not None:
                raw = raw_api.create(**kwargs)
                self.notices.report_usage(self.service, raw.headers)
                result = raw.parse()
            else:
                result = api.create(**kwargs)
        except Exception as exc:
            log.info("Whisper API failed: %s", exc)  # notices layer warns the user
            raise SpeechServiceError("The cloud speech service is unavailable.") from exc

        text = (getattr(result, "text", "") or "").strip()
        segments = getattr(result, "segments", None) or []
        probs = [_segment_value(s, "no_speech_prob") for s in segments]
        return "" if is_phantom(text, probs) else text
