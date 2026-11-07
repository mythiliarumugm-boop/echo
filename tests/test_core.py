from __future__ import annotations

import datetime

import pytest

from echo.brain.rules import RuleBasedBrain
from echo.config import load_settings
from echo.core.conversation import Conversation
from echo.core.orchestrator import (
    Assistant,
    clean_for_speech,
    greeting,
    is_affirmative,
    is_exit_command,
)
from echo.errors import ConfigError
from tests.conftest import RecordingOutput, ScriptedInput


def test_clean_for_speech():
    assert clean_for_speech("It is 6:42 PM — **nice**") == "It is 6:42 PM - nice"
    assert clean_for_speech("**") == ""


def test_conversation_keeps_only_recent_messages():
    conv = Conversation(max_messages=3)
    for i in range(5):
        conv.add_user(f"u{i}")
    assert [m.content for m in conv.messages] == ["u2", "u3", "u4"]
    assert conv.last_user_text == "u4"


@pytest.mark.parametrize(
    ("hour", "expected"), [(8, "Good morning"), (13, "Good afternoon"), (20, "Good evening")]
)
def test_greeting(hour, expected):
    assert greeting(datetime.datetime(2026, 1, 1, hour)) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [("goodbye", True), ("ok bye echo", True), ("stop", True),
     ("start the stopwatch", False), ("what's the time", False)],
)
def test_exit_detection(text, expected):
    assert is_exit_command(text) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [("yes", True), ("yeah go ahead", True), ("no", False),
     ("no, don't do it", False), ("not okay", False), ("", False), (None, False)],
)
def test_affirmative(text, expected):
    assert is_affirmative(text) is expected


def test_assistant_loop(executor):
    ears = ScriptedInput([None, "", "what time is it", "goodbye", "never reached"])
    mouth = RecordingOutput()
    conv = Conversation()
    Assistant("Echo", ears, mouth, RuleBasedBrain(executor), conv).run()

    assert "Echo is online" in mouth.said[0]
    assert mouth.said[1] == "Sorry, I didn't catch that."  # None (silence) said nothing
    assert mouth.said[2].startswith("It is")
    assert mouth.said[3] == "Goodbye. Shutting down."
    assert len(conv.messages) == 2
    assert ears.lines == ["never reached"]


def test_ctrl_c_says_goodbye(executor):
    mouth = RecordingOutput()
    Assistant("Echo", ScriptedInput([]), mouth, RuleBasedBrain(executor), Conversation()).run()
    assert mouth.said[-1] == "Goodbye."


def test_default_settings_file_loads():
    settings = load_settings()
    assert settings.assistant.name == "Echo"
    assert settings.brain.system_prompt.startswith("You are Echo")


def test_unknown_setting_is_rejected(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text('[brain]\nprovidr = "openai"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="providr"):
        load_settings(bad)


def test_missing_file_gives_defaults(tmp_path):
    assert load_settings(tmp_path / "nope.toml").brain.provider == "rules"


def test_clean_for_speech_drops_repeated_sentence_and_fixes_glue():
    raw = ("We talked about percolation. I suggested union find.We talked about percolation. "
           "Version 2.5 is out.")
    assert clean_for_speech(raw) == (
        "We talked about percolation. I suggested union find. Version 2.5 is out.")
