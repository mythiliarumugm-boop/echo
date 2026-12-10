"""Echo's orb: a blue glow on screen that listens, thinks and pulses with the voice.

The window never moves or shakes: only the light inside it does. It is see-through,
click-through and never takes the keyboard focus, so it can't get in the way of your
work or of a screen task.

Try it without starting Echo (nothing is sent anywhere):

    python -m echo.ui.orb --demo

Needs the `orb` extra (PySide6).
"""

from __future__ import annotations

import enum
import math
import sys
import threading
import time
from dataclasses import dataclass

import numpy as np


class OrbState(enum.Enum):
    HIDDEN = "hidden"
    LISTENING = "listening"   # breathing; ripples with your voice
    THINKING = "thinking"     # a slow swirl
    SPEAKING = "speaking"     # pulses with Echo's voice
    WORKING = "working"       # small, in a corner, during screen tasks
    ERROR = "error"           # amber for a moment


@dataclass(frozen=True)
class Palette:
    core: tuple[int, int, int] = (235, 250, 255)    # almost white, a little icy
    inner: tuple[int, int, int] = (90, 200, 255)    # bright sky blue
    outer: tuple[int, int, int] = (30, 90, 255)     # deep electric blue
    ring: tuple[int, int, int] = (120, 220, 255)
    error: tuple[int, int, int] = (255, 170, 60)


BLUE = Palette()


# -- the maths, kept free of Qt so it can be tested anywhere -----------------------------
def loudness(samples: np.ndarray) -> float:
    """0..1 loudness of a chunk of audio (RMS, scaled so speech lands around 0.3–0.9)."""
    if samples.size == 0:
        return 0.0
    data = samples.astype(np.float32)
    if samples.dtype == np.int16:
        data /= 32768.0
    rms = float(np.sqrt(np.mean(np.square(data))))
    return min(1.0, rms * 6.0)


class Smoother:
    """Rises fast and falls slowly, so the pulse feels alive instead of jittery."""

    def __init__(self, rise: float = 0.6, fall: float = 0.12) -> None:
        self.rise, self.fall, self.value = rise, fall, 0.0

    def step(self, target: float) -> float:
        k = self.rise if target > self.value else self.fall
        self.value += (max(0.0, min(1.0, target)) - self.value) * k
        return self.value


def glow_scale(state: OrbState, level: float, t: float) -> float:
    """How big the glow is right now (1.0 = resting size)."""
    match state:
        case OrbState.SPEAKING:
            return 1.0 + 0.45 * level
        case OrbState.LISTENING:
            return 1.0 + 0.04 * math.sin(t * 2.2) + 0.25 * level   # breathing + your voice
        case OrbState.THINKING:
            return 0.95 + 0.03 * math.sin(t * 4.0)
        case OrbState.HIDDEN:
            return 0.0
        case _:
            return 1.0


# -- the window ------------------------------------------------------------------------
def make_orb(size: int = 260, palette: Palette = BLUE):
    """Create the orb window (PySide6 must be installed and a QApplication running)."""
    from PySide6.QtCore import QPointF, Qt, QTimer
    from PySide6.QtGui import QBrush, QColor, QGuiApplication, QPainter, QPen, QRadialGradient
    from PySide6.QtWidgets import QWidget

    def colour(rgb: tuple[int, int, int], alpha: float) -> QColor:
        return QColor(*rgb, max(0, min(255, int(alpha * 255))))

    class Orb(QWidget):
        def __init__(self) -> None:
            super().__init__(None, Qt.WindowType.FramelessWindowHint
                             | Qt.WindowType.WindowStaysOnTopHint
                             | Qt.WindowType.Tool
                             | Qt.WindowType.WindowTransparentForInput
                             | Qt.WindowType.WindowDoesNotAcceptFocus)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            self.setWindowTitle("Echo orb")
            self.state = OrbState.HIDDEN
            self.level = 0.0           # 0..1, set from any thread
            self._smooth = Smoother()
            self._start = time.monotonic()
            self.resize(size, size)
            self._center_on_screen()
            self._timer = QTimer(self)
            self._timer.timeout.connect(self._tick)
            self._timer.start(16)      # ~60 frames a second

        def set_state(self, state: OrbState) -> None:
            self.state = state

        def _center_on_screen(self) -> None:
            screen = QGuiApplication.primaryScreen().availableGeometry()
            self.move(screen.center().x() - self.width() // 2,
                      screen.center().y() - self.height() // 2)

        def _tick(self) -> None:
            visible = self.state is not OrbState.HIDDEN
            if visible != self.isVisible():
                self.setVisible(visible)
                if visible:
                    _no_activate(int(self.winId()))
            if visible:
                self._smooth.step(self.level)
                self.update()

        def paintEvent(self, _event) -> None:  # noqa: N802 (Qt's name)
            t = time.monotonic() - self._start
            level = self._smooth.value
            scale = glow_scale(self.state, level, t)
            c = QPointF(self.width() / 2, self.height() / 2)
            base = self.width() * 0.22
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            accent = palette.error if self.state is OrbState.ERROR else palette.outer

            # 1. the soft outer glow
            r = min(self.width() / 2, base * 2.1 * scale)
            g = QRadialGradient(c, r)
            g.setColorAt(0.0, colour(palette.inner, 0.55))
            g.setColorAt(0.45, colour(accent, 0.28 + 0.25 * level))
            g.setColorAt(1.0, colour(accent, 0.0))
            p.setBrush(QBrush(g))
            p.drawEllipse(c, r, r)

            # 2. the bright core
            core = base * (0.8 + 0.25 * (scale - 1.0))
            g = QRadialGradient(c, core)
            g.setColorAt(0.0, colour(palette.core, 1.0))
            g.setColorAt(0.5, colour(palette.inner, 0.95))
            g.setColorAt(1.0, colour(accent, 0.0))
            p.setBrush(QBrush(g))
            p.drawEllipse(c, core, core)

            # 3. rings: a swirl while thinking, ripples while listening or speaking
            p.setBrush(Qt.BrushStyle.NoBrush)
            if self.state is OrbState.THINKING:
                for i in range(3):
                    pen = QPen(colour(palette.ring, 0.75 - 0.2 * i), 3)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    p.setPen(pen)
                    rr = base * (1.25 + 0.18 * i)
                    start = int((t * (140 + 60 * i)) % 360 * 16)
                    p.drawArc(int(c.x() - rr), int(c.y() - rr), int(2 * rr), int(2 * rr),
                              start, 80 * 16)
            elif self.state in (OrbState.LISTENING, OrbState.SPEAKING):
                for i in range(2):
                    phase = (t * 0.8 + i / 2) % 1.0
                    rr = base * (1.0 + 0.9 * phase) * (1.0 + 0.3 * level)
                    p.setPen(QPen(colour(palette.ring, (1 - phase) * (0.25 + 0.5 * level)), 2))
                    p.drawEllipse(c, rr, rr)
            p.end()

    return Orb()


def _no_activate(hwnd: int) -> None:
    """Windows: never take the focus and let clicks pass through, even after showing."""
    if sys.platform != "win32":
        return
    import ctypes

    gwl_exstyle, ws_ex_noactivate, ws_ex_transparent, ws_ex_layered, ws_ex_toolwindow = (
        -20, 0x08000000, 0x00000020, 0x00080000, 0x00000080)
    user32 = ctypes.windll.user32
    style = user32.GetWindowLongW(hwnd, gwl_exstyle)
    user32.SetWindowLongW(hwnd, gwl_exstyle, style | ws_ex_noactivate | ws_ex_transparent
                          | ws_ex_layered | ws_ex_toolwindow)


# -- the demo ----------------------------------------------------------------------------
DEMO_LINE = ("Hi, I'm Echo. This is how I look while I talk. "
             "When I stop speaking, the light settles down again.")


def speak_with_level(text: str, set_level) -> None:
    """Speak `text` with the Windows voice, playing it ourselves so the loudness of
    each 20 ms chunk can drive the orb."""
    import os
    import tempfile
    import wave

    import sounddevice as sd
    import win32com.client

    path = os.path.join(tempfile.gettempdir(), "echo_orb_demo.wav")
    stream = win32com.client.Dispatch("SAPI.SpFileStream")
    stream.Open(path, 3)                      # 3 = create for writing
    voice = win32com.client.Dispatch("SAPI.SpVoice")
    voice.AudioOutputStream = stream
    voice.Speak(text)
    stream.Close()
    with wave.open(path, "rb") as w:
        rate, channels = w.getframerate(), w.getnchannels()
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    os.remove(path)
    audio = audio.reshape(-1, channels)
    chunk = rate // 50
    pos = 0

    def callback(out, frames, _time, _status) -> None:
        nonlocal pos
        piece = audio[pos:pos + frames]
        out[:len(piece)] = piece
        out[len(piece):] = 0
        set_level(loudness(piece))
        pos += frames
        if pos >= len(audio):
            raise sd.CallbackStop

    with sd.OutputStream(samplerate=rate, channels=channels, dtype="int16",
                         blocksize=chunk, callback=callback) as out:
        while out.active:
            time.sleep(0.05)
    set_level(0.0)


def listen_with_level(seconds: float, set_level) -> None:
    """Let the orb ripple with the microphone (nothing is recorded or sent)."""
    import sounddevice as sd

    def callback(data, _frames, _time, _status) -> None:
        set_level(loudness(data[:, 0]))

    with sd.InputStream(channels=1, samplerate=16000, blocksize=320, callback=callback):
        time.sleep(seconds)
    set_level(0.0)


def demo() -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(sys.argv)
    orb = make_orb()

    def set_level(value: float) -> None:
        orb.level = value

    def script() -> None:
        time.sleep(0.5)
        print("Listening: say something and watch the ripples (6 s)...")
        orb.set_state(OrbState.LISTENING)
        try:
            listen_with_level(6, set_level)
        except Exception as exc:  # no microphone: just breathe
            print(f"(no microphone: {exc})")
            time.sleep(6)
        print("Thinking (3 s)...")
        orb.set_state(OrbState.THINKING)
        time.sleep(3)
        print("Speaking (turn the sound up to hear it)...")
        orb.set_state(OrbState.SPEAKING)
        try:
            speak_with_level(DEMO_LINE, set_level)
        except Exception as exc:
            print(f"(couldn't speak: {exc}); showing a pretend voice instead")
            end = time.monotonic() + 6
            while time.monotonic() < end:
                set_level(abs(math.sin(time.monotonic() * 7)) * 0.8)
                time.sleep(0.02)
        orb.set_state(OrbState.LISTENING)
        time.sleep(2)
        orb.set_state(OrbState.HIDDEN)
        time.sleep(0.3)
        app.quit()

    threading.Thread(target=script, daemon=True).start()
    app.exec()


if __name__ == "__main__":
    if "--demo" in sys.argv:
        demo()
    else:
        print(__doc__)
