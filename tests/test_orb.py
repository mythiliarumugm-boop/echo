from __future__ import annotations

import numpy as np
import pytest

from echo.ui.orb import OrbState, Smoother, glow_scale, loudness


def test_loudness_of_silence_and_speech():
    assert loudness(np.zeros(320, dtype=np.int16)) == 0.0
    assert loudness(np.array([], dtype=np.int16)) == 0.0
    speech = (np.sin(np.linspace(0, 60, 320)) * 6000).astype(np.int16)
    assert 0.5 < loudness(speech) <= 1.0
    assert loudness(np.full(320, 32767, dtype=np.int16)) == 1.0   # capped


def test_smoother_rises_fast_and_falls_slowly():
    s = Smoother()
    up = s.step(1.0)
    assert up > 0.5
    down = s.step(0.0)
    assert up - down < 0.2          # falls gently, so the pulse doesn't flicker


def test_glow_follows_the_voice_only_while_speaking():
    assert glow_scale(OrbState.SPEAKING, 1.0, 0) > glow_scale(OrbState.SPEAKING, 0.0, 0)
    assert glow_scale(OrbState.THINKING, 1.0, 0) == glow_scale(OrbState.THINKING, 0.0, 0)
    assert glow_scale(OrbState.HIDDEN, 1.0, 0) == 0.0


def test_the_window_is_click_through_and_never_takes_focus(monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from echo.ui.orb import make_orb

    app = QApplication.instance() or QApplication([])
    orb = make_orb()
    flags = orb.windowFlags()
    assert flags & Qt.WindowType.WindowTransparentForInput
    assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
    assert orb.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    orb.set_state(OrbState.SPEAKING)
    orb.level = 0.8
    assert not orb.grab().toImage().isNull()   # it draws
    app.processEvents()


def test_presence_rests_by_wake_state_and_stacks_busy_states():
    from echo.ui.presence import OrbPresence

    awake = {"v": False}
    p = OrbPresence(awake=lambda: awake["v"], start_process=False)
    try:
        with p.busy(OrbState.THINKING):
            assert p.state is OrbState.THINKING
            with p.busy(OrbState.WORKING), p.busy(OrbState.SPEAKING):
                assert p.state is OrbState.WORKING     # stays in its corner during a task
            assert p.state is OrbState.THINKING
        assert p.state is OrbState.HIDDEN              # asleep
        awake["v"] = True
        with p.busy(OrbState.SPEAKING):
            p.set_level(0.7)
        assert p.state is OrbState.LISTENING and p._level.value == 0.0
    finally:
        p.stop()


def test_without_an_orb_presence_does_nothing():
    from echo.ui.presence import presence

    with presence().busy(OrbState.SPEAKING):
        presence().set_level(0.5)


class FakeStream:
    """Calls the audio callback like sounddevice would, in one go."""
    def __init__(self, samplerate, channels, dtype, blocksize, callback):
        self.blocksize, self.callback, self.active = blocksize, callback, True
        self.played = 0

    def __enter__(self):
        import sounddevice

        out = np.zeros((self.blocksize, 1), dtype=np.int16)
        try:
            while True:
                self.callback(out, self.blocksize, None, None)
                self.played += 1
        except sounddevice.CallbackStop:
            self.active = False
        return self

    def __exit__(self, *exc):
        return False


def test_play_reports_each_chunks_loudness_and_stops_early():
    import threading

    from echo.speech.tts.sapi_tts import play
    from echo.ui.orb import loudness

    audio = (np.sin(np.linspace(0, 400, 16000)) * 8000).astype(np.int16).reshape(-1, 1)
    levels: list[float] = []
    play(audio, 16000, levels.append, threading.Event(), FakeStream, loudness)
    assert len(levels) == 51 and max(levels) > 0.5 and levels[-1] == 0.0   # 50 chunks + reset

    stop = threading.Event()
    stop.set()
    levels.clear()
    play(audio, 16000, levels.append, stop, FakeStream, loudness)
    assert len(levels) == 2                                               # one chunk, then stop


def test_the_blob_changes_shape_and_grows_wilder_with_the_voice():
    from echo.ui.orb import LAYERS, blob_radii

    angles = np.linspace(0, 2 * np.pi, 120, endpoint=False)
    waves = LAYERS[0][0]
    a = blob_radii(waves, angles, 0.0, OrbState.LISTENING, 0.0)
    b = blob_radii(waves, angles, 2.0, OrbState.LISTENING, 0.0)
    assert not np.allclose(a, b)                                   # not a fixed shape
    assert a.std() > 0.02                                          # not a circle
    loud = blob_radii(waves, angles, 0.0, OrbState.SPEAKING, 1.0)
    assert loud.std() > a.std() and loud.max() <= 1.45             # wilder, but stays inside
