"""Command-line entry point.

    python -m echo              # voice mode (microphone + speakers)
    python -m echo --text       # type instead of talk
    python -m echo --brain rules
"""

from __future__ import annotations

import argparse
import dataclasses
import logging
import sys
from pathlib import Path

from echo import __version__
from echo.app import build_assistant
from echo.config import PROJECT_ROOT, load_settings
from echo.errors import EchoError


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="echo", description="Echo voice assistant")
    parser.add_argument("--text", action="store_true", help="use keyboard/console instead of voice")
    parser.add_argument("--config", help="path to a settings TOML file")
    parser.add_argument("--brain", choices=["openai", "rules"], help="override [brain].provider")
    parser.add_argument("-v", "--verbose", action="store_true", help="show debug logs")
    parser.add_argument("--list-devices", action="store_true", help="list microphones and exit")
    parser.add_argument("--mic-test", action="store_true", help="check microphone level and exit")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser.parse_args(argv)


def setup_logging(verbose: bool, log_file: str) -> None:
    """Console: warnings (or everything with -v). File: info and up, rotated at 1 MB x 3."""
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)

    console = logging.StreamHandler()
    console.setLevel(logging.DEBUG if verbose else logging.WARNING)
    noisy = ("pypdf", "echo.knowledge.loaders")  # PDF-parser chatter: log file only
    console.addFilter(lambda r: verbose or not r.name.startswith(noisy))
    console.setFormatter(fmt)
    root.addHandler(console)

    if log_file:
        from logging.handlers import RotatingFileHandler

        path = Path(log_file)
        path = path if path.is_absolute() else PROJECT_ROOT / path
        path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3,
                                           encoding="utf-8")
        file_handler.setLevel(logging.INFO)
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)

    if not verbose:  # one INFO line per HTTP request is noise in the log file
        for name in ("httpx", "httpx2", "httpcore", "openai", "faster_whisper", "pypdf"):
            logging.getLogger(name).setLevel(logging.WARNING)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    # Windows consoles default to cp1252; LLM replies often contain characters outside it.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if args.mic_test:
        from echo.speech.mic_test import run_mic_test

        run_mic_test(load_settings(args.config).audio.input_device)
        return 0
    if args.list_devices:
        from echo.speech.recorder import list_input_devices

        print("Microphones (* = Windows default). Set [audio].input_device to use another:")
        print("\n".join(list_input_devices()))
        return 0

    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass

    try:
        settings = load_settings(args.config)
        setup_logging(args.verbose, settings.notices.log_file)
        if args.brain:
            settings = dataclasses.replace(
                settings, brain=dataclasses.replace(settings.brain, provider=args.brain)
            )
        build_assistant(settings, text_mode=args.text).run()
    except EchoError as exc:
        print(f"Echo could not start: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
