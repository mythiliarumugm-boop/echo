from __future__ import annotations

import pytest

from echo.evals.stt import PHRASES, load_clip, normalize, save_wav, word_errors


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Priya's birthday is on the 3rd of June.", "priya's birthday is on the third of june"),
        ("Call Arjun at 5:30 PM", "call arjun at five thirty pm"),
        ("Monday the 12th at 10 a.m.", "monday the twelfth at ten am"),
        ("23 multiplied by 17", "twenty three multiplied by seventeen"),
        ("the 21st and 40th", "the twenty first and fortieth"),
        ("Echo, what’s up?", "echo what's up"),
    ],
)
def test_normalize(raw, expected):
    assert normalize(raw) == expected


def test_word_errors():
    assert word_errors("Open YouTube.", "open youtube") == (0, 2)
    assert word_errors("Echo, open Paint.", "open paint") == (1, 3)  # deletion
    assert word_errors("my sister Priya", "my sister Prius") == (1, 3)  # substitution
    assert word_errors("on the third of June", "on the 3rd of june") == (0, 5)


def test_thirty_phrases():
    assert len(PHRASES) == 30


def test_wav_roundtrip(tmp_path):
    pcm = bytes(range(200)) * 10
    save_wav(tmp_path / "x.wav", pcm)
    clip = load_clip(tmp_path / "x.wav")
    assert clip.data == pcm and clip.sample_rate == 16000 and clip.sample_width == 2


@pytest.mark.parametrize(
    ("ref", "hyp"),
    [
        ("How many kilometres is it?", "How many kilometers is it?"),
        ("Can you summarise it?", "Can you summarize it?"),
        ("call Arjun at five thirty", "call Arjun at 5.30"),
        ("on Monday at ten AM", "on Monday at 10am"),
        ("my wifi password", "my Wi-Fi password"),
    ],
)
def test_spelling_and_format_differences_are_not_errors(ref, hyp):
    assert word_errors(ref, hyp)[0] == 0
