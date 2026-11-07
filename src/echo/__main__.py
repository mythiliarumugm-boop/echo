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

from echo import __version__
from echo.app import build_assistant
from echo.config import load_settings
from echo.errors import EchoError


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="echo", description="Echo voice assistant")
    parser.add_argument("--text", action="store_true", help="use keyboard/console instead of voice")
    parser.add_argument("--config", help="path to a settings TOML file")
    parser.add_argument("--brain", choices=["openai", "rules"], help="override [brain].provider")
    parser.add_argument("-v", "--verbose", action="store_true", help="show debug logs")
    parser.add_argument("--list-devices", action="store_true", help="list microphones and exit")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    # Windows consoles default to cp1252; LLM replies often contain characters outside it.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if args.list_devices:
        from echo.speech.recorder import list_input_devices

        print("Microphones (* = Windows default). Set [audio].input_device to use another:")
        print("\n".join(list_input_devices()))
        return 0
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass

    try:
        settings = load_settings(args.config)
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
