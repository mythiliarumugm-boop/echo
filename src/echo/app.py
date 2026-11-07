"""Composition root: build a ready-to-run Assistant from Settings.

This is the only module that knows which concrete provider classes exist.
Provider imports are lazy, so optional dependencies (openai, audio libraries)
are only needed when that provider is actually selected.
"""

from __future__ import annotations

import logging
import os

from echo.brain.base import Brain
from echo.brain.fallback import FallbackBrain
from echo.brain.rules import RuleBasedBrain
from echo.channels.base import InputChannel, OutputChannel
from echo.config import Settings
from echo.core.conversation import Conversation
from echo.core.executor import ToolExecutor
from echo.core.orchestrator import Assistant
from echo.core.safety import PermissionPolicy
from echo.errors import ConfigError
from echo.skills.base import SkillRegistry
from echo.skills.builtin import register_builtin_skills

log = logging.getLogger(__name__)


def build_channels(settings: Settings, text_mode: bool) -> tuple[InputChannel, OutputChannel]:
    name = settings.assistant.name
    if text_mode:
        from echo.channels.console import ConsoleInput, ConsoleOutput

        return ConsoleInput(), ConsoleOutput(name)

    from echo.channels.voice import VoiceInput, VoiceOutput
    from echo.speech.recorder import MicrophoneRecorder

    if settings.stt.provider == "google":
        from echo.speech.stt.google import GoogleSpeechToText

        stt = GoogleSpeechToText(settings.stt.language)
    else:
        raise ConfigError(f"Unknown speech-to-text provider: {settings.stt.provider}")

    if settings.tts.provider == "pyttsx3":
        from echo.speech.tts.pyttsx3_tts import Pyttsx3TextToSpeech

        tts = Pyttsx3TextToSpeech(settings.tts.rate)
    else:
        raise ConfigError(f"Unknown text-to-speech provider: {settings.tts.provider}")

    keepalive = None
    if settings.tts.keep_audio_awake:
        from echo.speech.keepalive import AudioKeepAlive

        keepalive = AudioKeepAlive()
        keepalive.start()

    return (
        VoiceInput(MicrophoneRecorder(settings.audio), stt),
        VoiceOutput(tts, name, keepalive=keepalive),
    )


def build_brain(settings: Settings, executor: ToolExecutor, registry: SkillRegistry) -> Brain:
    cfg = settings.brain
    rules = RuleBasedBrain(executor, settings.assistant.name)

    if cfg.provider == "rules":
        return rules
    if cfg.provider == "openai":
        api_key = os.environ.get(cfg.api_key_env, "").strip()
        if not api_key:
            log.warning("%s is not set; using the offline rule-based brain.", cfg.api_key_env)
            print(f"(No {cfg.api_key_env} found in .env - running in offline keyword mode.)")
            return rules
        from echo.brain.openai_brain import OpenAIBrain

        llm = OpenAIBrain(
            executor,
            registry,
            cfg.model,
            cfg.system_prompt,
            api_key=api_key,
            base_url=cfg.base_url or None,
            fallback_models=cfg.fallback_models,
        )
        return FallbackBrain(llm, rules) if cfg.fallback_to_rules else llm

    raise ConfigError(f"Unknown brain provider: {cfg.provider}")


def build_assistant(settings: Settings, text_mode: bool = False) -> Assistant:
    ears, mouth = build_channels(settings, text_mode)
    registry = register_builtin_skills(SkillRegistry())

    assistant_ref: list[Assistant] = []

    def confirm(question: str) -> bool:
        return assistant_ref[0].ask_yes_no(question)

    policy = PermissionPolicy(confirm if settings.safety.confirm_by_voice else None)
    executor = ToolExecutor(registry, policy)
    brain = build_brain(settings, executor, registry)

    assistant = Assistant(
        settings.assistant.name,
        ears,
        mouth,
        brain,
        Conversation(max_messages=settings.brain.max_history),
    )
    assistant_ref.append(assistant)
    return assistant
