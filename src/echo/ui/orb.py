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
    """A blue ombre (deep navy at the edge to pale blue in the middle) with gold light."""
    deep: tuple[int, int, int] = (5, 12, 62)        # midnight navy: the outer edge
    mid: tuple[int, int, int] = (30, 78, 215)       # royal blue
    light: tuple[int, int, int] = (140, 185, 255)   # light blue
    core: tuple[int, int, int] = (232, 241, 255)    # pale blue-white, never green
    gold: tuple[int, int, int] = (255, 190, 70)     # the highlights
    error: tuple[int, int, int] = (255, 150, 60)    # amber, for a moment


BLUE = Palette()


# -- the maths, kept free of Qt so it can be tested anywhere -----------------------------
def loudness(samples: np.ndarray) -> float:
    """0..1 loudness of a chunk of audio (RMS, scaled so speech lands around 0.3–0.8)."""
    if samples.size == 0:
        return 0.0
    data = samples.astype(np.float32)
    if samples.dtype == np.int16:
        data /= 32768.0
    rms = float(np.sqrt(np.mean(np.square(data))))
    return min(1.0, rms * 4.5)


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


# -- the shape: a blob of light that keeps changing ------------------------------------
# Each layer is a wobbly outline: r(angle) = 1 + a sum of slow waves around the edge.
LAYERS = (  # (waves as (count, strength, speed, phase), colour key, opacity)
    (((2, 0.10, 0.55, 0.0), (3, 0.07, -0.8, 1.3), (5, 0.04, 1.3, 2.1)), "body", 1.0),
    (((2, 0.09, -0.7, 2.4), (4, 0.06, 1.1, 0.4), (6, 0.03, -1.6, 1.7)), "inner", 0.55),
    (((3, 0.08, 0.9, 4.0), (5, 0.05, -1.2, 3.1), (7, 0.03, 2.0, 0.9)), "gold", 0.6),
)


def blob_radii(waves, angles: np.ndarray, t: float, state: OrbState,
               level: float) -> np.ndarray:
    """Radius (1.0 = resting) at each angle. More voice = bigger, livelier waves;
    thinking = faster swirl."""
    speed = {OrbState.THINKING: 2.4, OrbState.SPEAKING: 1.4}.get(state, 1.0)
    wild = 1.0 + (1.6 * level if state in (OrbState.SPEAKING, OrbState.LISTENING) else 0.0)
    r = np.ones_like(angles)
    for count, strength, wave_speed, phase in waves:
        r += strength * wild * np.sin(count * angles + wave_speed * speed * t + phase)
    return np.clip(r, 0.6, 1.45)


# -- the window ------------------------------------------------------------------------
def make_orb(size: int = 260, palette: Palette = BLUE):
    """Create the orb window (PySide6 must be installed and a QApplication running)."""
    from PySide6.QtCore import QPointF, Qt, QTimer
    from PySide6.QtGui import (
        QBrush,
        QColor,
        QConicalGradient,
        QGuiApplication,
        QPainter,
        QPainterPath,
        QPen,
        QRadialGradient,
    )
    from PySide6.QtWidgets import QWidget

    angles = np.linspace(0, 2 * math.pi, 120, endpoint=False)
    cos, sin = np.cos(angles), np.sin(angles)

    def colour(rgb: tuple[int, int, int], alpha: float) -> QColor:
        return QColor(*rgb, max(0, min(255, int(alpha * 255))))

    def blob(c: QPointF, radius: float, radii: np.ndarray) -> QPainterPath:
        xs, ys = c.x() + radius * radii * cos, c.y() + radius * radii * sin
        path = QPainterPath(QPointF(xs[0], ys[0]))
        n = len(xs)
        for i in range(n):  # smooth curve through the points (midpoint quadratic)
            j = (i + 1) % n
            path.quadTo(QPointF(xs[j], ys[j]),
                        QPointF((xs[j] + xs[(j + 1) % n]) / 2, (ys[j] + ys[(j + 1) % n]) / 2))
        path.closeSubpath()
        return path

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
            self._placed: OrbState | None = None
            self.resize(size, size)
            self._place()
            self._timer = QTimer(self)
            self._timer.timeout.connect(self._tick)
            self._timer.start(16)      # ~60 frames a second

        def set_state(self, state: OrbState) -> None:
            self.state = state

        def _place(self) -> None:
            """Middle of the screen; a small corner badge during screen tasks."""
            screen = QGuiApplication.primaryScreen().availableGeometry()
            if self.state is OrbState.WORKING:
                small = max(80, size // 3)
                self.resize(small, small)
                self.move(screen.right() - small - 16, screen.bottom() - small - 16)
            else:
                self.resize(size, size)
                self.move(screen.center().x() - size // 2, screen.center().y() - size // 2)
            self._placed = self.state

        def _tick(self) -> None:
            visible = self.state is not OrbState.HIDDEN
            if visible and (self._placed is OrbState.WORKING) != (self.state is OrbState.WORKING):
                self._place()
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
            base = self.width() * 0.22 * scale
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            body, inner, gold = (blob_radii(w, angles, t, self.state, level) for w, _, _ in LAYERS)
            edge = palette.error if self.state is OrbState.ERROR else palette.deep
            limit = self.width() * 0.48 / 1.45

            # 1. a soft navy halo: the body's shape, bigger and fainter
            for grow, alpha in ((1.5, 0.06), (1.3, 0.1), (1.15, 0.16)):
                p.setBrush(colour(edge, alpha * (1 + level)))
                p.drawPath(blob(c, min(limit, base * grow), body))

            # 2. the body: blue ombre from pale blue in the middle to navy at the edge
            r = min(limit, base)
            g = QRadialGradient(c, r * 1.45)
            g.setColorAt(0.0, colour(palette.core, 0.97))
            g.setColorAt(0.22, colour(palette.light, 0.95))
            g.setColorAt(0.48, colour(palette.mid, 0.93))
            g.setColorAt(0.72, colour(edge, 0.92))   # light to dark: navy well before the edge
            g.setColorAt(1.0, colour(edge, 0.85))
            p.setBrush(QBrush(g))
            p.drawPath(blob(c, r, body))

            # 3. a lighter current moving inside it
            g = QRadialGradient(c, r)
            g.setColorAt(0.0, colour(palette.light, 0.55 + 0.3 * level))
            g.setColorAt(1.0, colour(palette.mid, 0.0))
            p.setBrush(QBrush(g))
            p.drawPath(blob(c, r * 0.72, inner))

            # 4. gold highlights: light catching parts of the edge, drifting round
            shine = QConicalGradient(c, (t * 40) % 360)
            for stop, a in ((0.0, 1.0), (0.14, 0.15), (0.24, 0.0), (0.33, 0.85), (0.45, 0.1),
                            (0.58, 0.95), (0.7, 0.1), (0.8, 0.0), (0.9, 0.6), (1.0, 1.0)):
                shine.setColorAt(stop, colour(palette.gold, a * (0.85 + 0.15 * level)))
            gold_path = blob(c, r * 1.01, body + 0.04 * (gold - 1.0))  # rides the edge
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
            p.setPen(QPen(QBrush(shine), 12 + 8 * level))    # a soft golden glow...
            p.setOpacity(0.35)
            p.drawPath(gold_path)
            p.setOpacity(1.0)
            p.setPen(QPen(QBrush(shine), 2.6 + 1.8 * level))  # ...a bright gold line...
            p.drawPath(gold_path)
            swirl = QConicalGradient(c, (-t * 55) % 360)     # ...and gold currents inside
            for stop, a in ((0.0, 0.7), (0.2, 0.0), (0.5, 0.55), (0.7, 0.0), (1.0, 0.7)):
                swirl.setColorAt(stop, colour(palette.gold, a * (0.6 + 0.4 * level)))
            p.setPen(QPen(QBrush(swirl), 1.6 + level))
            p.drawPath(blob(c, r * 0.72, inner))
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

            # 5. a small pale-blue heart that brightens with the voice
            p.setPen(Qt.PenStyle.NoPen)
            heart = base * (0.3 + 0.2 * level)
            g = QRadialGradient(c, heart)
            g.setColorAt(0.0, colour(palette.core, 0.65 + 0.3 * level))
            g.setColorAt(1.0, colour(palette.core, 0.0))
            p.setBrush(QBrush(g))
            p.drawEllipse(c, heart, heart)
            p.end()

    return Orb()


def run_orb_process(state_value, level_value, size: int = 260) -> None:
    """Entry point of the orb's own process: show whatever state Echo shares with it.
    Ends by itself when Echo does."""
    import multiprocessing

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    states = list(OrbState)
    app = QApplication.instance() or QApplication([])
    orb = make_orb(size)
    parent = multiprocessing.parent_process()

    def sync() -> None:
        if parent is not None and not parent.is_alive():
            app.quit()
            return
        orb.state = states[max(0, min(len(states) - 1, state_value.value))]
        orb.level = level_value.value

    timer = QTimer()
    timer.timeout.connect(sync)
    timer.start(20)
    app.exec()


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
