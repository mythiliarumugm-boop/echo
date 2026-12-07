"""Google Calendar + Gmail. Needs a one-time sign-in: python -m echo.accounts connect google
(see docs/SETUP_GOOGLE.md). The token is stored locally in data/accounts/ (git-ignored)."""

from __future__ import annotations

import base64
import datetime as dt
import email.utils
import logging
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any

from echo.accounts.base import Event, Mail

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/calendar.events",
          "https://www.googleapis.com/auth/gmail.readonly",
          "https://www.googleapis.com/auth/gmail.send"]


def load_credentials(token_path: Path):
    """Saved credentials (refreshed if expired), or None if the user hasn't connected yet."""
    if not token_path.exists():
        return None
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token_path.write_text(creds.to_json(), encoding="utf-8")
    return creds if creds.valid else None


def connect(client_path: Path, token_path: Path) -> None:
    """One-time browser sign-in; saves the token for later runs."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(str(client_path), SCOPES)
    creds = flow.run_local_server(port=0)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json(), encoding="utf-8")


def _parse_google_time(value: dict) -> tuple[dt.datetime, bool]:
    if "dateTime" in value:
        return dt.datetime.fromisoformat(value["dateTime"]).astimezone().replace(tzinfo=None), False
    return dt.datetime.fromisoformat(value["date"]), True


def _header(headers: list[dict], name: str) -> str:
    return next((h["value"] for h in headers if h["name"].lower() == name.lower()), "")


def _plain_text(payload: dict) -> str:
    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "replace")
    for part in payload.get("parts", []) or []:
        text = _plain_text(part)
        if text:
            return text
    return ""


class GoogleAccount:
    name = "Google"

    def __init__(self, calendar: Any, gmail: Any) -> None:
        self.calendar = calendar
        self.gmail = gmail

    @classmethod
    def from_token(cls, token_path: Path) -> GoogleAccount | None:
        creds = load_credentials(token_path)
        if creds is None:
            return None
        from googleapiclient.discovery import build

        return cls(build("calendar", "v3", credentials=creds, cache_discovery=False),
                   build("gmail", "v1", credentials=creds, cache_discovery=False))

    # -- calendar ------------------------------------------------------------------------
    def events(self, start: dt.datetime, end: dt.datetime) -> list[Event]:
        res = self.calendar.events().list(
            calendarId="primary", timeMin=start.astimezone().isoformat(),
            timeMax=end.astimezone().isoformat(), singleEvents=True, orderBy="startTime",
            maxResults=100).execute()
        out = []
        for item in res.get("items", []):
            s, all_day = _parse_google_time(item["start"])
            e, _ = _parse_google_time(item["end"])
            out.append(Event(item.get("summary", "(no title)"), s, e, item.get("location", ""),
                             "Google", all_day))
        return out

    def add_event(self, title: str, start: dt.datetime, end: dt.datetime,
                  location: str = "") -> str:
        body = {"summary": title,
                "start": {"dateTime": start.astimezone().isoformat()},
                "end": {"dateTime": end.astimezone().isoformat()}}
        if location:
            body["location"] = location
        self.calendar.events().insert(calendarId="primary", body=body).execute()
        return f"Added to your Google Calendar: {title}, {start:%A %d %B at %I:%M %p}."

    # -- mail --------------------------------------------------------------------------
    def _summaries(self, query: str, count: int) -> list[Mail]:
        users = self.gmail.users()
        res = users.messages().list(userId="me", q=query, maxResults=count).execute()
        out = []
        for ref in res.get("messages", []):
            msg = users.messages().get(userId="me", id=ref["id"], format="metadata",
                                       metadataHeaders=["From", "Subject", "Date"]).execute()
            headers = msg.get("payload", {}).get("headers", [])
            received = email.utils.parsedate_to_datetime(_header(headers, "Date") or
                                                         "Thu, 1 Jan 1970 00:00:00 +0000")
            out.append(Mail(msg["id"], _header(headers, "From"),
                            _header(headers, "Subject") or "(no subject)",
                            received.astimezone().replace(tzinfo=None),
                            "UNREAD" in msg.get("labelIds", []), msg.get("snippet", ""),
                            "", "Google"))
        return out

    def recent(self, count: int = 10, unread_only: bool = False) -> list[Mail]:
        return self._summaries("in:inbox" + (" is:unread" if unread_only else ""), count)

    def search(self, query: str, count: int = 10) -> list[Mail]:
        return self._summaries(query, count)

    def get(self, mail_id: str) -> Mail | None:
        msg = self.gmail.users().messages().get(userId="me", id=mail_id, format="full").execute()
        headers = msg.get("payload", {}).get("headers", [])
        received = email.utils.parsedate_to_datetime(_header(headers, "Date"))
        return Mail(msg["id"], _header(headers, "From"), _header(headers, "Subject"),
                    received.astimezone().replace(tzinfo=None),
                    "UNREAD" in msg.get("labelIds", []), msg.get("snippet", ""),
                    _plain_text(msg.get("payload", {})) or msg.get("snippet", ""), "Google")

    def send(self, to: str, subject: str, body: str) -> str:
        message = MIMEText(body)
        message["to"], message["subject"] = to, subject
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        self.gmail.users().messages().send(userId="me", body={"raw": raw}).execute()
        return f"Sent from Gmail to {to}: {subject}."
