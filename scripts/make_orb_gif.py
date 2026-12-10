"""Render the orb demo GIF for the README, off-screen, pulsing to a real voice.

    python scripts/make_orb_gif.py docs/media/orb.gif

Nothing on the screen is captured: the orb is drawn into images directly.
"""

from __future__ import annotations

import os
import sys
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # must be set before Qt starts

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from echo.ui import orb as O  # noqa: E402, N812

FPS, SIZE, BG = 20, 240, (13, 17, 23)   # GitHub's dark background
LINE = "Hi, I'm Echo. I can find your files, open apps and do tasks on your screen."


def voice_levels() -> list[float]:
    from echo.speech.tts.sapi_tts import SapiTextToSpeech

    rate, audio = SapiTextToSpeech()._render(LINE)
    step = rate // FPS
    return [O.loudness(audio[i:i + step]) for i in range(0, len(audio), step)]


def main(out: str) -> None:
    app = QApplication([])  # noqa: F841 (Qt needs one to exist)
    orb = O.make_orb(SIZE)
    script = ([(O.OrbState.LISTENING, 0.05)] * (2 * FPS)
              + [(O.OrbState.THINKING, 0.0)] * int(1.6 * FPS)
              + [(O.OrbState.SPEAKING, level) for level in voice_levels()]
              + [(O.OrbState.LISTENING, 0.05)] * int(1.2 * FPS))
    frames, smooth = [], O.Smoother()
    for i, (state, level) in enumerate(script):
        orb.set_state(state)
        orb._smooth.value = smooth.step(level)
        orb._start = time.monotonic() - i / FPS
        image = QImage(SIZE, SIZE, QImage.Format.Format_ARGB32)
        image.fill(QColor(*BG))
        painter = QPainter(image)
        painter.drawImage(0, 0, orb.grab().toImage())
        painter.end()
        pixels = np.frombuffer(image.constBits(), np.uint8).reshape(SIZE, SIZE, 4)
        rgb = pixels[:, :, [2, 1, 0]].copy()   # Qt stores BGRA
        frames.append(Image.fromarray(rgb).convert("P", palette=Image.ADAPTIVE, colors=128))
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=1000 // FPS,
                   loop=0, optimize=True, disposal=2)
    print(len(frames), "frames,", round(os.path.getsize(out) / 1e6, 2), "MB")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "docs/media/orb.gif")
