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
