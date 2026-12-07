"""Classic Outlook (desktop) through its local COM interface: no sign-in or keys needed,
it uses whatever accounts Outlook itself is signed in to."""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from echo.accounts.base import Event, Mail

log = logging.getLogger(__name__)

OL_FOLDER_INBOX, OL_FOLDER_CALENDAR, OL_MAIL_ITEM, OL_MAIL_CLASS = 6, 9, 0, 43


def _to_dt(value: Any) -> dt.datetime:
    """COM dates arrive as pywintypes datetimes (timezone-aware); use naive local time."""
    d = dt.datetime(value.year, value.month, value.day, value.hour, value.minute)
    return d


def _outlook_date(d: dt.datetime) -> str:
    return d.strftime("%m/%d/%Y %I:%M %p")  # the format Outlook's Restrict() expects


class OutlookAccount:
    name = "Outlook"

    def __init__(self, app: Any | None = None) -> None:
        if app is None:
            import win32com.client

            app = win32com.client.Dispatch("Outlook.Application")
        self.app = app
        self.ns = app.GetNamespace("MAPI")

    # -- calendar ------------------------------------------------------------------------
    def _calendars(self):
        for store in self.ns.Stores:
            try:
                yield store.DisplayName, store.GetDefaultFolder(OL_FOLDER_CALENDAR)
            except Exception:  # stores without a calendar (shared, archive, ...)
                continue

    def events(self, start: dt.datetime, end: dt.datetime) -> list[Event]:
        found: list[Event] = []
        for account, folder in self._calendars():
            items = folder.Items
            items.IncludeRecurrences = True
            items.Sort("[Start]")
            restricted = items.Restrict(
                f"[Start] < '{_outlook_date(end)}' AND [End] > '{_outlook_date(start)}'")
            for item in restricted:
                try:
                    found.append(Event(str(item.Subject or "(no title)"), _to_dt(item.Start),
                                       _to_dt(item.End), str(item.Location or ""), account,
                                       bool(item.AllDayEvent)))
                except Exception as exc:
                    log.debug("skipping a calendar item: %s", exc)
                if len(found) > 200:
                    break
        return sorted(found, key=lambda e: e.start)

    def add_event(self, title: str, start: dt.datetime, end: dt.datetime,
                  location: str = "") -> str:
        item = self.app.CreateItem(1)  # olAppointmentItem
        item.Subject = title
        item.Start = start.strftime("%Y-%m-%d %H:%M")
        item.End = end.strftime("%Y-%m-%d %H:%M")
        if location:
            item.Location = location
        item.ReminderSet = True
        item.ReminderMinutesBeforeStart = 15
        item.Save()
        return f"Added to your Outlook calendar: {title}, {start:%A %d %B at %I:%M %p}."

    # -- mail --------------------------------------------------------------------------
    def _inbox_items(self):
        items = self.ns.GetDefaultFolder(OL_FOLDER_INBOX).Items
        items.Sort("[ReceivedTime]", True)
        return items

    def _mail(self, item, with_body: bool = False) -> Mail | None:
        if getattr(item, "Class", None) != OL_MAIL_CLASS:
            return None  # meeting requests, receipts...
        body = str(item.Body or "")
        return Mail(str(item.EntryID), str(item.SenderName or item.SenderEmailAddress or ""),
                    str(item.Subject or "(no subject)"), _to_dt(item.ReceivedTime),
                    bool(item.UnRead), " ".join(body.split())[:160],
                    body if with_body else "", "Outlook")

    def recent(self, count: int = 10, unread_only: bool = False) -> list[Mail]:
        items = self._inbox_items()
        if unread_only:
            items = items.Restrict("[UnRead] = True")
        out: list[Mail] = []
        for item in items:
            mail = self._mail(item)
            if mail:
                out.append(mail)
            if len(out) >= count:
                break
        return out

    def search(self, query: str, count: int = 10) -> list[Mail]:
        words = [w.lower() for w in query.split() if len(w) > 1]
        out: list[Mail] = []
        for i, item in enumerate(self._inbox_items()):
            if i > 2000 or len(out) >= count:  # recent mail only: keeps search fast
                break
            mail = self._mail(item)
            if mail and all(w in f"{mail.sender} {mail.subject} {mail.preview}".lower()
                            for w in words):
                out.append(mail)
        return out

    def get(self, mail_id: str) -> Mail | None:
        try:
            return self._mail(self.ns.GetItemFromID(mail_id), with_body=True)
        except Exception:
            # the model may pass the short id shown in lists: find it among recent mail
            for mail in self.recent(200):
                if mail.id.endswith(mail_id):
                    return self._mail(self.ns.GetItemFromID(mail.id), with_body=True)
        return None

    def send(self, to: str, subject: str, body: str) -> str:
        mail = self.app.CreateItem(OL_MAIL_ITEM)
        mail.To = to
        mail.Subject = subject
        mail.Body = body
        mail.Send()
        return f"Sent from Outlook to {to}: {subject}."
