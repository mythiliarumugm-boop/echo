"""`python -m echo --mic-test`: is the microphone level right for speech recognition?

Records a few seconds while you speak, then reports how loud your voice was
compared with the room, and what to change. Measured on 2026-11-07: clips whose
voice peaked at ~1-7 % of full scale lost words like "Echo"; aim for 25-85 %.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SAMPLE_RATE = 16000


@dataclass(frozen=True)
class MicReport:
    peak_pct: float        # loudest moment, % of full scale
    voice_pct: float       # typical level while speaking (95th percentile of 20 ms frames)
    noise_pct: float       # typical level of the room (10th percentile)
    verdict: str           # "silent" | "too quiet" | "quiet" | "good" | "too loud"
    advice: str


def analyse(samples: np.ndarray) -> MicReport:
    audio = samples.astype(np.float32) / 32768.0
    frame = SAMPLE_RATE // 50  # 20 ms
    n = max(1, len(audio) // frame)
    rms = np.sqrt(np.mean(audio[: n * frame].reshape(n, frame) ** 2, axis=1))
    peak = float(np.max(np.abs(audio))) * 100 if len(audio) else 0.0
    voice = float(np.percentile(rms, 95)) * 100
    noise = float(np.percentile(rms, 10)) * 100

    if peak >= 98:
        verdict, advice = "too loud", ("Your voice is clipping (distorted). Lower the input "
                                       "volume a little, or sit further from the mic.")
    elif peak < 3 or voice < 2 * max(noise, 0.05):
        verdict, advice = "silent", ("Almost no voice was picked up. Check that the right "
                                     "microphone is selected and not muted, then try again.")
    elif peak < 15:
        verdict, advice = "too quiet", ("Too quiet: words like 'Echo' get lost. Raise Input "
                                        "volume to 80-100 in Windows Settings > System > Sound "
                                        "> Input for this microphone, or move closer.")
    elif peak < 25:
        verdict, advice = "quiet", ("A bit quiet. It will work, but raising the input volume "
                                    "or moving closer will improve accuracy.")
    else:
        verdict, advice = "good", "Good level for speech recognition."
    return MicReport(round(peak, 1), round(voice, 1), round(noise, 2), verdict, advice)


def bar(pct: float, width: int = 30) -> str:
    filled = min(width, int(round(pct / 100 * width)))
    return "#" * filled + "." * (width - filled)


def run_mic_test(input_device: str = "", seconds: float = 4.0) -> MicReport:
    import sounddevice as sd

    from echo.speech.recorder import resolve_input_device

    device = resolve_input_device(input_device)
    name = sd.query_devices(device if device is not None else sd.default.device[0])["name"]
    print(f"Microphone: {name}")
    input("When ready, press Enter and say: \"Echo, what time is it?\" in your normal voice...")
    print(f"(recording {seconds:g} s)")
    data = sd.rec(int(seconds * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1,
                  dtype="int16", device=device)
    sd.wait()
    report = analyse(data[:, 0])
    print(f"\n  loudest moment  {bar(report.peak_pct)} {report.peak_pct:5.1f} %  (aim 25-85 %)")
    print(f"  your voice      {bar(report.voice_pct)} {report.voice_pct:5.1f} %")
    print(f"  room noise      {bar(report.noise_pct)} {report.noise_pct:5.2f} %")
    print(f"\n  Verdict: {report.verdict.upper()} - {report.advice}")
    return report
