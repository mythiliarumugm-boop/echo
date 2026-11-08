"""Speech-to-text evaluation: record your own voice once, then score every STT provider on it.

    python -m echo.evals.stt record          # read 30 phrases aloud (~5 min)
    python -m echo.evals.stt record --redo 7 # re-record phrase 7
    python -m echo.evals.stt score           # WER + latency for each available provider

Recordings stay in data/eval/ (git-ignored: it's your voice).
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path

from echo.config import PROJECT_ROOT
from echo.speech.audio import AudioClip

EVAL_DIR = PROJECT_ROOT / "data" / "eval"
SAMPLE_RATE = 16000
GROQ_PACING_SECONDS = 3.2  # Groq free tier: 20 speech requests per minute

# Mix of what Echo actually hears: commands, names, numbers, dates, long and short,
# plus a few to say quietly or quickly (marked in brackets, not part of the reference).
PHRASES: list[tuple[str, str]] = [
    ("Echo, what time is it?", ""),
    ("Open YouTube.", ""),
    ("Search for the best biryani in Chennai.", ""),
    ("Tell me about black holes.", ""),
    ("Echo, remember that my sister Priya's birthday is on the third of June.", ""),
    ("What's the weather like in Bangalore tomorrow?", ""),
    ("Open Notepad and then open the calculator.", ""),
    ("Remind me to call Arjun at five thirty in the evening.", ""),
    ("How many kilometres is it from Mumbai to Goa?", ""),
    ("Echo, tell me a joke.", "say it quietly"),
    ("What is twenty three multiplied by seventeen?", ""),
    ("Explain how vaccines work in simple words.", ""),
    ("Search Google for flights to Singapore in December.", ""),
    ("Who wrote the book Wings of Fire?", ""),
    ("Echo, what's today's date?", "say it quickly"),
    ("Play some relaxing music.", ""),
    ("My meeting with Kavya is on Monday the twelfth at ten AM.", ""),
    ("What did we talk about yesterday?", ""),
    ("Open GitHub.", ""),
    ("Can you summarise my rental agreement?", ""),
    ("Set a timer for fifteen minutes.", ""),
    ("Echo, goodbye.", ""),
    ("Translate good morning into Tamil.", ""),
    ("What is the capital of Australia?", "say it quietly"),
    ("Remember that my wifi password is stored in the blue notebook.", ""),
    ("Search for Python tutorials for beginners.", ""),
    ("How do I make masala chai?", ""),
    ("Echo, open Paint.", "say it quickly"),
    ("Please read the notice period clause from my lease document and tell me "
     "how many months of notice I need to give before moving out.", "long sentence"),
    ("Thank you, that's all for now.", ""),
]

# --------------------------------------------------------------------------- scoring

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
         "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
         "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_ORDINAL = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
            "nine": "ninth", "twelve": "twelfth"}


def number_to_words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if n < 1000:
        rest = n % 100
        return _ONES[n // 100] + " hundred" + ("" if rest == 0 else " " + number_to_words(rest))
    if n < 10000 and n % 1000 == 0:
        return _ONES[n // 1000] + " thousand"
    return str(n)


def ordinal_words(n: int) -> str:
    words = number_to_words(n).split()
    last = words[-1]
    if last in _ORDINAL:
        words[-1] = _ORDINAL[last]
    elif last.endswith("y"):
        words[-1] = last[:-1] + "ieth"
    else:
        words[-1] = last + "th"
    return " ".join(words)


def normalize(text: str) -> str:
    """Lowercase, spell out numbers ("3rd" -> "third", "5:30" -> "five thirty"), no punctuation."""

    def clock(m: re.Match) -> str:
        minutes = "" if m[2] == "00" else " " + number_to_words(int(m[2]))
        return number_to_words(int(m[1])) + minutes

    text = text.lower().replace("’", "'")
    text = re.sub(r"\b(\d{1,2})[:.](\d{2})\b", clock, text)            # 5:30 and 5.30
    text = re.sub(r"\b(\d+)\s*([ap])\.?m\.?\b", r"\1 \2m", text)          # 10am -> 10 am
    text = re.sub(r"\b(\d+)(st|nd|rd|th)\b", lambda m: ordinal_words(int(m[1])), text)
    text = re.sub(r"\b\d+\b", lambda m: number_to_words(int(m[0])), text)
    text = re.sub(r"\ba\.?m\.?\b", "am", text)
    text = re.sub(r"\bp\.?m\.?\b", "pm", text)
    text = text.replace("-", " ")
    text = re.sub(r"[^\w\s']", " ", text)
    words = [SPELLING.get(w, w) for w in text.split()]
    return re.sub(r"\bwi fi\b", "wifi", " ".join(words))


# British vs American spellings are not recognition errors.
SPELLING = {"kilometres": "kilometers", "kilometre": "kilometer", "summarise": "summarize",
            "summarised": "summarized", "colour": "color", "favourite": "favorite",
            "centre": "center", "metres": "meters", "organise": "organize"}


def word_errors(reference: str, hypothesis: str) -> tuple[int, int]:
    """(edit distance in words, reference length) after normalisation."""
    ref, hyp = normalize(reference).split(), normalize(hypothesis).split()
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1], len(ref)


@dataclass
class ProviderScore:
    name: str
    errors: int = 0
    words: int = 0
    latencies: list[float] | None = None
    failures: int = 0

    @property
    def wer(self) -> float:
        return self.errors / self.words if self.words else 0.0


# --------------------------------------------------------------------------- recording

def _clip_path(index: int) -> Path:
    return EVAL_DIR / f"{index:02d}.wav"


def save_wav(path: Path, pcm: bytes, sample_rate: int = SAMPLE_RATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)


def load_clip(path: Path) -> AudioClip:
    with wave.open(str(path)) as w:
        return AudioClip(w.readframes(w.getnframes()), w.getframerate(), w.getsampwidth())


def _record_until_enter() -> bytes:
    import numpy as np
    import sounddevice as sd

    chunks: list = []
    done = threading.Event()

    def callback(indata, frames, t, status):
        chunks.append(indata.copy())

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", callback=callback):
        threading.Thread(target=lambda: (input(), done.set()), daemon=True).start()
        done.wait()
    return np.concatenate(chunks).tobytes() if chunks else b""


def record(redo: list[int] | None) -> None:
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    (EVAL_DIR / "phrases.json").write_text(
        json.dumps([p for p, _ in PHRASES], indent=2), encoding="utf-8"
    )
    todo = [i for i in range(1, len(PHRASES) + 1)
            if (redo and i in redo) or (not redo and not _clip_path(i).exists())]
    if not todo:
        print("All phrases already recorded. Use --redo N to re-record one.")
        return
    print(f"{len(todo)} phrase(s) to record. For each: press Enter, read it aloud in your "
          "normal voice, then press Enter again.\n")
    for i in todo:
        text, note = PHRASES[i - 1]
        print(f"[{i:02d}/{len(PHRASES)}] {text}" + (f"   ({note})" if note else ""))
        input("   Enter to start...")
        print("   ● recording - Enter to stop")
        pcm = _record_until_enter()
        save_wav(_clip_path(i), pcm)
        print(f"   saved {len(pcm) / 2 / SAMPLE_RATE:.1f}s\n")
    print(f"Done. Recordings are in {EVAL_DIR}. Next: python -m echo.evals.stt score")


# --------------------------------------------------------------------------- scoring run

def available_providers() -> dict:
    """Every STT provider that can run right now (missing keys or models are skipped)."""
    from echo.app import build_stt_engine
    from echo.config import load_settings

    settings = load_settings()
    found = {}
    for name in ("groq", "local", "google"):
        engine = build_stt_engine(name, settings)
        if engine is None:
            print(f"(skipping {name}: not available - see the warning above)")
        else:
            found[name] = engine
    return found


def score(only: list[str] | None) -> None:
    clips = sorted(EVAL_DIR.glob("[0-9][0-9].wav"))
    if not clips:
        print("No recordings yet. Run: python -m echo.evals.stt record")
        return
    providers = {k: v for k, v in available_providers().items() if not only or k in only}
    results: dict[str, ProviderScore] = {}
    details: list[dict] = []

    for name, stt in providers.items():
        s = ProviderScore(name, latencies=[])
        print(f"Scoring {name} on {len(clips)} clips"
              + (" (paced to stay under Groq's 20 requests/minute, ~2 min)" if name == "groq"
                 else "") + " ...", flush=True)
        for n, path in enumerate(clips):
            if name == "groq" and n:
                time.sleep(GROQ_PACING_SECONDS)
            idx = int(path.stem)
            reference = PHRASES[idx - 1][0]
            t = time.perf_counter()
            try:
                hyp = stt.transcribe(load_clip(path))
            except Exception as exc:  # count it and keep going
                hyp = ""
                s.failures += 1
                print(f"  {name} #{idx:02d} failed: {exc}")
            s.latencies.append(time.perf_counter() - t)
            err, n = word_errors(reference, hyp)
            s.errors += err
            s.words += n
            details.append({"provider": name, "phrase": idx, "reference": reference,
                            "hypothesis": hyp, "errors": err, "words": n})
            if err:
                print(f"  {name:8s} #{idx:02d} {err} err  heard: {hyp!r}")
        results[name] = s

    print(f"\n{'provider':10s} {'WER':>6s} {'p50 s':>6s} {'p90 s':>6s} {'fails':>5s}"
          f"  ({len(clips)} clips)")
    for s in sorted(results.values(), key=lambda s: s.wer):
        lat = sorted(s.latencies)
        p50, p90 = statistics.median(lat), lat[min(len(lat) - 1, int(len(lat) * 0.9))]
        print(f"{s.name:10s} {s.wer * 100:5.1f}% {p50:6.2f} {p90:6.2f} {s.failures:5d}")

    out = EVAL_DIR / f"results-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps({
        "summary": {s.name: {"wer": s.wer, "p50": statistics.median(s.latencies),
                             "failures": s.failures} for s in results.values()},
        "details": details}, indent=2), encoding="utf-8")
    print(f"\nDetails saved to {out}")


def parse_phrase_numbers(tokens: list[str], parser: argparse.ArgumentParser) -> list[int]:
    """Accept '1 5 8', '1,5,8' or '1, 5, 8' -> [1, 5, 8]; reject anything else clearly."""
    numbers = []
    for part in ",".join(tokens).split(","):
        part = part.strip()
        if not part:
            continue
        if not part.isdigit() or not 1 <= int(part) <= len(PHRASES):
            parser.error(f"{part!r} is not a phrase number (use 1 to {len(PHRASES)})")
        numbers.append(int(part))
    return sorted(set(numbers))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m echo.evals.stt")
    sub = parser.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser("record", help="record the test phrases with your microphone")
    rec.add_argument("phrases", nargs="*", help="phrase numbers to re-record, e.g. 1 5 8 or 1,5,8")
    rec.add_argument("--redo", nargs="+", default=[], help="same as the plain numbers")
    sc = sub.add_parser("score", help="score STT providers on the recordings")
    sc.add_argument("--only", nargs="+", help="provider names to score")
    args = parser.parse_args(argv)

    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env")
    if args.cmd == "record":
        record(parse_phrase_numbers(args.phrases + args.redo, parser) or None)
    else:
        score(args.only)


if __name__ == "__main__":
    main()
