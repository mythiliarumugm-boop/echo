from __future__ import annotations

import dataclasses

from echo.app import build_brain
from echo.brain.fallback import FallbackBrain
from echo.brain.rules import RuleBasedBrain
from echo.config import BrainConfig, Settings


def settings_with(**brain) -> Settings:
    return dataclasses.replace(Settings(), brain=BrainConfig(provider="openai", **brain))


def test_missing_key_falls_back_to_rules(monkeypatch, executor, registry):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    brain = build_brain(settings_with(api_key_env="GROQ_API_KEY"), executor, registry)
    assert isinstance(brain, RuleBasedBrain)


def test_key_and_base_url_reach_the_client(monkeypatch, executor, registry):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    brain = build_brain(
        settings_with(api_key_env="GROQ_API_KEY", base_url="https://api.groq.com/openai/v1"),
        executor,
        registry,
    )
    assert isinstance(brain, FallbackBrain)
    client = brain.primary.client
    assert client.api_key == "test-key"
    assert str(client.base_url).startswith("https://api.groq.com/openai/v1")
