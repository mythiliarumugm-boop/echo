from __future__ import annotations

import pytest

from echo.channels.voice import VoiceInput
from echo.speech.audio import AudioClip
from echo.speech.wake_phrase import (
    OfflineWakeListener,
    is_quit_command,
    is_sleep_command,
    is_wake_phrase,
    resolve_model_dir,
)

SECOND = 16000 * 2  # bytes of 16 kHz int16 audio


@pytest.mark.parametrize("text", [
    "Hey Echo, come online.", "hey echo come online", "Echo, come online please",
    "Okay Echo, come online now", "hey ego come online",     # how Whisper heard a voice
    "I could come online", "Hey eko, come on line.", "Hi Echo come online"])
def test_wake_phrase_variants(text):
    assert is_wake_phrase(text)


@pytest.mark.parametrize("text", [
    "", "Come online when you can", "I'll come online in a minute", "Come online",
    "Hey Echo, what time is it?", "Can you come online later tonight with everyone",
    "The class is online today", "Echo", "my friends come online after nine",
    "Hey, are you coming online later?"])
def test_not_the_wake_phrase(text):
    assert not is_wake_phrase(text)


def test_sleep_and_quit_commands():
    for text in ("Goodbye", "Echo, go offline.", "go to sleep", "bye", "That's all, Echo",
                 "good night"):
        assert is_sleep_command(text), text
    for text in ("Echo, shut down.", "exit", "quit", "shutdown now"):
        assert is_quit_command(text), text
        assert not is_sleep_command(text)
    assert not is_sleep_command("say goodbye to my sister")
    assert not is_quit_command("how do I exit vim")


def test_model_folder_or_its_snapshot(tmp_path):
    assert resolve_model_dir(tmp_path) is None
    snap = tmp_path / "snapshots" / "abc"
    snap.mkdir(parents=True)
    (snap / "model.bin").write_bytes(b"x")
    assert resolve_model_dir(tmp_path) is None          # incomplete download
    (snap / "tokenizer.json").write_text("{}")
    assert resolve_model_dir(tmp_path) == snap
    (tmp_path / "model.bin").write_bytes(b"x")
    assert resolve_model_dir(tmp_path) == tmp_path


class OfflineSTT:
    def __init__(self, text):
        self.text, self.calls = text, 0

    def transcribe(self, clip):
        self.calls += 1
        return self.text


def test_offline_listener_skips_sentences_too_long_or_short_to_be_the_phrase():
    stt = OfflineSTT("Hey Echo, come online")
    listener = OfflineWakeListener(stt, max_seconds=4.0)
    assert listener.heard(AudioClip(b"\0" * int(1.5 * SECOND), 16000))
    assert not listener.heard(AudioClip(b"\0" * (6 * SECOND), 16000))   # a long sentence
    assert not listener.heard(AudioClip(b"\0" * 1000, 16000))           # a click
    assert stt.calls == 1


# -- the listening loop ------------------------------------------------------------------
class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class Mic:
    def __init__(self, n):
        self.left = n

    def record(self, max_wait=None, flush=True):
        if self.left <= 0:
            return None
        self.left -= 1
        return AudioClip(b"\0" * SECOND, 16000)


class CloudSTT:
    """The ONLINE speech service: every call here means audio left the PC."""

    def __init__(self, lines):
        self.lines, self.calls = list(lines), 0

    def transcribe(self, clip):
        self.calls += 1
        return self.lines.pop(0)


class Wake:
    def __init__(self, answers):
        self.answers = list(answers)

    def heard(self, clip):
        return self.answers.pop(0)


def ears(n, cloud_lines=(), wake=(), mode="both", asleep=True, idle=600.0):
    cloud = CloudSTT(cloud_lines)
    said: list[str] = []
    clock = Clock()
    v = VoiceInput(Mic(n), cloud, continuation_wait=0, mode=mode, say=said.append, clock=clock,
                   wake_listener=Wake(wake), start_asleep=asleep, idle_seconds=idle,
                   greeting=lambda: "Good evening. Echo is online. How can I help?")
    return v, cloud, said, clock


def test_asleep_nothing_goes_online_until_the_wake_phrase():
    v, cloud, said, _ = ears(4, cloud_lines=["what's on my calendar"],
                             wake=[False, False, True])
    assert v.asleep
    assert v.hear() is None and v.hear() is None      # background talk: dropped locally
    assert cloud.calls == 0
    assert v.hear() is None                            # "Hey Echo, come online"
    assert not v.asleep and said == ["Good evening. Echo is online. How can I help?"]
    assert cloud.calls == 0
    assert v.hear() == "what's on my calendar"        # first request: no "Echo" needed
    assert cloud.calls == 1


def test_hotkey_wakes_echo_and_takes_that_sentence():
    v, cloud, said, _ = ears(1, cloud_lines=["open spotify"], wake=[])
    v.arm()
    assert v.hear() == "open spotify"
    assert not v.asleep and said == []


def test_goes_back_to_sleep_after_being_quiet_before_sending_anything():
    v, cloud, said, clock = ears(2, cloud_lines=[], wake=[False, False], asleep=False, idle=60)
    clock.t += 61
    assert v.hear() is None
    assert v.asleep and cloud.calls == 0               # that sentence stayed on the PC
    assert said == ["I'm going offline. Say hey Echo, come online when you need me."]


def test_hotkey_mode_sends_nothing_without_the_key():
    v, cloud, _, _ = ears(2, cloud_lines=["volume up"], mode="hotkey", asleep=False)
    assert v.hear() is None and cloud.calls == 0
    v.arm()
    assert v.hear() == "volume up" and cloud.calls == 1


def test_without_the_offline_model_echo_never_sleeps():
    v = VoiceInput(Mic(0), CloudSTT([]), mode="both", start_asleep=True, wake_listener=None)
    assert not v.can_sleep and not v.asleep
    v.sleep()
    assert not v.asleep


# -- the assistant ---------------------------------------------------------------------
class SleepyEars:
    def __init__(self, lines, can_sleep=True):
        self.lines, self.can_sleep, self.asleep = list(lines), can_sleep, False
        self.slept = self.replies = 0

    def hear(self):
        return self.lines.pop(0)

    def sleep(self):
        self.slept += 1

    def replied(self):
        self.replies += 1


def assistant(ears):
    from echo.brain.rules import RuleBasedBrain
    from echo.core.conversation import Conversation
    from echo.core.executor import ToolExecutor
    from echo.core.orchestrator import Assistant
    from echo.core.safety import PermissionPolicy
    from echo.skills.base import SkillRegistry
    from tests.conftest import RecordingOutput

    mouth = RecordingOutput()
    brain = RuleBasedBrain(ToolExecutor(SkillRegistry(), PermissionPolicy()))
    return Assistant("Echo", ears, mouth, brain, Conversation()), mouth


def test_goodbye_sleeps_and_shut_down_quits():
    e = SleepyEars(["goodbye", "Echo, shut down"])
    a, mouth = assistant(e)
    assert a.handle(e.hear()) is True and e.slept == 1
    assert "Going offline" in mouth.said[-1]
    assert a.handle(e.hear()) is False
    assert mouth.said[-1] == "Shutting down. Goodbye."


def test_goodbye_still_quits_when_echo_cant_sleep():
    e = SleepyEars(["goodbye"], can_sleep=False)
    a, mouth = assistant(e)
    assert a.handle(e.hear()) is False


def test_a_plain_yes_answers_echos_question():
    e = SleepyEars(["yes"])
    a, _ = assistant(e)
    assert a.ask_yes_no("Should I delete it?") is True
    assert e.replies == 1  # the follow-up window was opened before listening


def test_background_falls_back_to_hotkey_only_without_the_model(tmp_path):
    import dataclasses

    from echo.__main__ import background_settings
    from echo.config import Settings

    s = Settings()
    no_model = dataclasses.replace(s, listen=dataclasses.replace(
        s.listen, wake_model_path=str(tmp_path / "missing")))
    assert background_settings(no_model).listen.mode == "hotkey"
    snap = tmp_path / "m"
    snap.mkdir()
    (snap / "model.bin").write_bytes(b"x")
    with_model = dataclasses.replace(s, listen=dataclasses.replace(
        s.listen, wake_model_path=str(snap), mode="always"))
    listen = background_settings(with_model).listen
    assert listen.start_asleep and listen.mode == "both"
