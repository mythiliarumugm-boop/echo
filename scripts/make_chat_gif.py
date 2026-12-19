"""Render the study and job-search demo GIF for the README, off-screen.

    python scripts/make_chat_gif.py docs/media/echo_study_jobs.gif

The lines are real replies from an end-to-end test run with sample files (a sample
resume and a made-up job post). The orb is drawn into images directly and moves with
the rendered voices: it ripples while you talk and pulses while Echo talks.
"""

from __future__ import annotations

import os
import sys
import textwrap
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # must be set before Qt starts

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from echo.ui import orb as O  # noqa: E402, N812

FPS, SPEED = 8, 1.6                  # frames per second, playback speed
W, H, ORB = 760, 300, 220
BG, YOU, ECHO, DIM = (13, 17, 23), (139, 148, 158), (230, 237, 243), (110, 118, 129)
FONT = "C:/Windows/Fonts/segoeui.ttf"

SCRIPT = [
    ("you", "Echo, quiz me on union find, two questions."),
    ("echo", "Okay, 2 questions on Union Find. Answer out loud, say skip to pass, "
             "or stop the quiz to end."),
    ("echo", "Question 1. What does the find operation return in a Union-Find "
             "data structure?"),
    ("you", "It returns the root of the tree that the element belongs to."),
    ("echo", "Correct: it returns the root (canonical site) of the component "
             "containing the element."),
    ("you", "Echo, how well do my resumes fit this job?"),
    ("echo", "For Software Engineering Intern (Summer 2027) at Example Labs, your best "
             "fit is Sample Resume, at 45 out of 100. It shows Python, SQL, Git and data "
             "structures and algorithms. It's missing Go, PostgreSQL, Docker and "
             "Kubernetes."),
]


def levels(text: str, tts) -> list[float]:
    rate, audio = tts._render(text)
    step = int(rate * SPEED / FPS)
    return [O.loudness(audio[i:i + step]) for i in range(0, len(audio), step)]


def wrap(text: str) -> list[str]:
    return textwrap.wrap(text, 44)


def main(out: str) -> None:
    from echo.speech.tts.sapi_tts import SapiTextToSpeech

    app = QApplication([])  # noqa: F841 (Qt needs one to exist)
    tts = SapiTextToSpeech()
    orb = O.make_orb(ORB)
    font, small = ImageFont.truetype(FONT, 21), ImageFont.truetype(FONT, 14)

    # (orb state, level, speaker, line, share of the line shown)
    plan = [(O.OrbState.LISTENING, 0.05, None, "", 0.0)] * FPS
    for speaker, line in SCRIPT:
        voice = levels(line, tts)
        if speaker == "you":
            for v in voice:   # the mic ripple: room noise ignored
                plan.append((O.OrbState.LISTENING, max(0.0, v - 0.06) * 1.6,
                             speaker, line, 1.0))
            plan += [(O.OrbState.THINKING, 0.0, speaker, line, 1.0)] * int(1.2 * FPS)
        else:
            for i, v in enumerate(voice):
                plan.append((O.OrbState.SPEAKING, v, speaker, line, (i + 1) / len(voice)))
            plan += [(O.OrbState.LISTENING, 0.05, speaker, line, 1.0)] * int(0.8 * FPS)
    plan += [(O.OrbState.LISTENING, 0.05, None, "", 0.0)] * FPS

    frames, smooth = [], O.Smoother()
    for i, (state, level, speaker, line, shown) in enumerate(plan):
        orb.set_state(state)
        orb._smooth.value = smooth.step(level)
        orb._start = time.monotonic() - i / FPS
        image = QImage(ORB, ORB, QImage.Format.Format_ARGB32)
        image.fill(QColor(*BG))
        painter = QPainter(image)
        painter.drawImage(0, 0, orb.grab().toImage())
        painter.end()
        pixels = np.frombuffer(image.constBits(), np.uint8).reshape(ORB, ORB, 4)
        frame = Image.new("RGB", (W, H), BG)
        frame.paste(Image.fromarray(pixels[:, :, [2, 1, 0]].copy()), (20, (H - ORB) // 2 - 10))
        draw = ImageDraw.Draw(frame)
        if speaker:
            words = line.split()
            text = " ".join(words[:max(1, round(len(words) * shown))])
            draw.text((270, 36), "You" if speaker == "you" else "Echo",
                      font=small, fill=DIM)
            colour = YOU if speaker == "you" else ECHO
            for row, part in enumerate(wrap(text)[:8]):
                draw.text((270, 60 + row * 28), part, font=font, fill=colour)
        draw.text((270, H - 28), "Test run with a sample resume and a made-up job post  ·  "
                  f"{SPEED:g}× speed", font=small, fill=DIM)
        frames.append(frame.convert("P", palette=Image.ADAPTIVE, colors=64))
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=1000 // FPS,
                   loop=0, optimize=True, disposal=2)
    print(len(frames), "frames,", round(os.path.getsize(out) / 1e6, 2), "MB")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "docs/media/echo_study_jobs.gif")
