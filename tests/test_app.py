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


def test_primary_backup_rules_chain(monkeypatch, executor, registry):
    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("OPENROUTER_API_KEY", "o")
    backup = BrainConfig(provider="openai", api_key_env="OPENROUTER_API_KEY", model="m2",
                         base_url="https://openrouter.ai/api/v1", timeout=10.0)
    brain = build_brain(
        settings_with(api_key_env="GROQ_API_KEY", model="m1", timeout=6.0,
                      extra_body={"reasoning_effort": "low"}, backup=backup),
        executor, registry,
    )
    # FallbackBrain(primary, FallbackBrain(backup, rules))
    assert brain.primary.model == "m1" and brain.primary.extra_body == {"reasoning_effort": "low"}
    assert brain.primary.client.timeout == 6.0 and brain.primary.client.max_retries == 0
    assert brain.fallback.primary.model == "m2"
    assert isinstance(brain.fallback.fallback, RuleBasedBrain)


def test_backup_used_when_primary_key_missing(monkeypatch, executor, registry):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "o")
    backup = BrainConfig(provider="openai", api_key_env="OPENROUTER_API_KEY", model="m2")
    brain = build_brain(settings_with(api_key_env="GROQ_API_KEY", backup=backup),
                        executor, registry)
    assert brain.primary.model == "m2" and isinstance(brain.fallback, RuleBasedBrain)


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
