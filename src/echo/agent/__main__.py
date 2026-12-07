"""See the screen the way Echo's agent does.

    python -m echo.agent screen              # the window you switch to within 3 s
    python -m echo.agent screen --delay 5 --screenshot
"""

from __future__ import annotations

import argparse
import sys
import time

from echo.agent.perception import UIAReader, capture, cleanup_screens
from echo.config import load_settings, resolve_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m echo.agent")
    sub = parser.add_subparsers(dest="command", required=True)
    screen = sub.add_parser("screen", help="list what Echo can see in the active window")
    screen.add_argument("--delay", type=float, default=3.0,
                        help="seconds to switch to the window you want (default 3)")
    screen.add_argument("--screenshot", action="store_true",
                        help="also save a screenshot of it (kept on this PC only)")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # window text can hold any character
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    cfg = load_settings().agent
    if args.delay > 0:
        print(f"Switch to the window you want Echo to look at... ({args.delay:g} s)")
        time.sleep(args.delay)
    started = time.perf_counter()
    seen = UIAReader(cfg.max_elements).read()
    took = time.perf_counter() - started
    text = seen.describe()
    print(text)
    print(f"\n{len(seen.elements)} items in {took:.2f} s, about {len(text) // 4} tokens."
          + (" Too little to work with: a screenshot would be used." if seen.needs_screenshot
             else ""))
    if args.screenshot:
        folder = resolve_path(cfg.screenshots_folder)
        cleanup_screens(folder, cfg.keep_screenshots_days)
        path = capture(seen, folder)
        print(f"Screenshot: {path}" if path
              else "No screenshot: this window looks private." if seen.private
              else "No screenshot (window too small, or Pillow is missing).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
