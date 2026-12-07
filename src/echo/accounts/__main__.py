"""python -m echo.accounts status | connect google"""

from __future__ import annotations

import argparse
import sys

from echo.config import load_settings, resolve_path


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python -m echo.accounts")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="which calendar/email accounts Echo can use")
    con = sub.add_parser("connect", help="one-time sign-in")
    con.add_argument("service", choices=["google"])
    args = parser.parse_args(argv)
    settings = load_settings()
    folder = resolve_path(settings.accounts.folder)

    if args.cmd == "connect":
        from echo.accounts.google import connect

        client = folder / "google_client.json"
        if not client.exists():
            print(f"First download your OAuth client file and save it as:\n  {client}\n"
                  "Step-by-step guide: docs/SETUP_GOOGLE.md")
            return 1
        connect(client, folder / "google_token.json")
        print("Google connected. Echo can now read your Google Calendar and Gmail.")
        return 0

    from echo.app import connect_accounts

    accounts = connect_accounts(settings)
    for name in ("outlook", "google"):
        print(f"  {name:8s} {'connected' if name in accounts else 'not connected'}")
    if "google" not in accounts:
        print("  To connect Google: see docs/SETUP_GOOGLE.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
