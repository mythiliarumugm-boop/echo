"""Command-line entry point.

    python -m echo              # voice mode (microphone + speakers)
    python -m echo --text       # type instead of talk
    python -m echo --brain rules
    python -m echo --background          # no window; asleep until "Hey Echo, come online"
    python -m echo --install-startup     # start with Windows (asleep) + Start menu shortcut
    python -m echo --uninstall-startup
"""

from __future__ import annotations

import argparse
import dataclasses
import logging
import os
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
    parser.add_argument("--background", action="store_true",
                        help="run without a window, asleep until \"Hey Echo, come online\"")
    parser.add_argument("--install-startup", action="store_true",
                        help="start Echo (asleep) with Windows and add it to the Start menu")
    parser.add_argument("--uninstall-startup", action="store_true",
                        help="remove the start-with-Windows and Start menu shortcuts")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser.parse_args(argv)


def background_settings(settings):
    """--background: start asleep. Without the offline wake model, fall back to the
    hotkey only - never send every sentence online from a hidden window."""
    from echo.speech.wake_phrase import resolve_model_dir

    listen = settings.listen
    path = Path(listen.wake_model_path)
    has_model = resolve_model_dir(path if path.is_absolute() else PROJECT_ROOT / path)
    if has_model and listen.offline_wake:
        mode = "both" if listen.mode == "always" else listen.mode
        listen = dataclasses.replace(listen, mode=mode, start_asleep=True)
    else:
        logging.getLogger(__name__).warning("no offline wake model: background Echo is "
                                            "push-to-talk only (%s)", listen.hotkey)
        listen = dataclasses.replace(listen, mode="hotkey")
    return dataclasses.replace(settings, listen=listen)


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
    if args.background:
        from echo.background import send_output_to_log

        send_output_to_log()  # pythonw: no console to print to
    if args.install_startup or args.uninstall_startup:
        from echo.background import install_shortcuts, uninstall_shortcuts

        if args.install_startup:
            for path in install_shortcuts():
                print(f"Added: {path}")
            print('Echo will start (asleep) when you sign in. Say "Hey Echo, come online".')
        else:
            removed = uninstall_shortcuts()
            print("\n".join(f"Removed: {p}" for p in removed) or "No Echo shortcuts found.")
        return 0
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
        instance = None
        if not args.text and os.name == "nt":  # one Echo on the microphone at a time
            from echo.background import claim_single_instance

            instance = claim_single_instance()
            if instance is None:
                print("Echo is already running. Say \"Hey Echo, come online\", "
                      "or \"Echo, shut down\" to stop it.")
                return 0
        if args.background:
            settings = background_settings(settings)
        build_assistant(settings, text_mode=args.text).run()
    except EchoError as exc:
        print(f"Echo could not start: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
