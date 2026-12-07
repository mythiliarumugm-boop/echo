"""Classic Outlook (desktop) through its local COM interface: no sign-in or keys needed.

Outlook exposes EVERY account it is signed in to, so Echo uses an allow-list
([accounts].outlook_accounts or ECHO_OUTLOOK_ACCOUNTS in .env): only those accounts'
calendars and inboxes are read, mail from any other account can't be opened by id,
and email is sent from an allowed account. An empty list means all accounts.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from echo.accounts.base import Event, Mail

log = logging.getLogger(__name__)

OL_FOLDER_INBOX, OL_FOLDER_CALENDAR, OL_MAIL_ITEM, OL_MAIL_CLASS = 6, 9, 0, 43
DISPID_SEND_USING_ACCOUNT = 64209  # pywin32 can't set SendUsingAccount as a property


def _to_dt(value: Any) -> dt.datetime:
    """COM dates arrive as pywintypes datetimes (timezone-aware); use naive local time."""
    return dt.datetime(value.year, value.month, value.day, value.hour, value.minute)


def _outlook_date(d: dt.datetime) -> str:
    return d.strftime("%m/%d/%Y %I:%M %p")  # the format Outlook's Restrict() expects


class OutlookAccount:
    name = "Outlook"

    def __init__(self, app: Any | None = None, allowed: list[str] | tuple[str, ...] = ()) -> None:
        if app is None:
            import win32com.client

            app = win32com.client.Dispatch("Outlook.Application")
        self.app = app
        self.ns = app.GetNamespace("MAPI")
        wanted = {a.strip().lower() for a in allowed if a.strip()}
        everyone = list(self.ns.Accounts)
        self.accounts = [a for a in everyone
                         if not wanted or str(a.SmtpAddress or "").lower() in wanted]
        if wanted and not self.accounts:
            raise ValueError("none of the allowed Outlook accounts are signed in to Outlook")
        self._store_ids = {a.DeliveryStore.StoreID for a in self.accounts}
        log.info("Outlook: using %d of %d account(s)", len(self.accounts), len(everyone))

    def _stores(self):
        for account in self.accounts:
            yield str(account.SmtpAddress or account.DisplayName), account.DeliveryStore

    # -- calendar ------------------------------------------------------------------------
    def events(self, start: dt.datetime, end: dt.datetime) -> list[Event]:
        found: list[Event] = []
        for account, store in self._stores():
            try:
                items = store.GetDefaultFolder(OL_FOLDER_CALENDAR).Items
            except Exception:  # no calendar in this store
                continue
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
        _, store = next(self._stores())
        item = store.GetDefaultFolder(OL_FOLDER_CALENDAR).Items.Add(1)  # olAppointmentItem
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
    def _mail(self, item, account: str = "", with_body: bool = False) -> Mail | None:
        if getattr(item, "Class", None) != OL_MAIL_CLASS:
            return None  # meeting requests, receipts...
        body = str(item.Body or "")
        return Mail(str(item.EntryID), str(item.SenderName or item.SenderEmailAddress or ""),
                    str(item.Subject or "(no subject)"), _to_dt(item.ReceivedTime),
                    bool(item.UnRead), " ".join(body.split())[:160],
                    body if with_body else "", account or "Outlook")

    def _inbox(self, unread_only: bool = False):
        """(account, items newest first) for each allowed inbox."""
        for account, store in self._stores():
            try:
                items = store.GetDefaultFolder(OL_FOLDER_INBOX).Items
            except Exception:
                continue
            items.Sort("[ReceivedTime]", True)
            yield account, (items.Restrict("[UnRead] = True") if unread_only else items)

    def recent(self, count: int = 10, unread_only: bool = False) -> list[Mail]:
        out: list[Mail] = []
        for account, items in self._inbox(unread_only):
            taken = 0
            for item in items:
                mail = self._mail(item, account)
                if mail:
                    out.append(mail)
                    taken += 1
                if taken >= count:
                    break
        out.sort(key=lambda m: m.received, reverse=True)
        return out[:count]

    def search(self, query: str, count: int = 10) -> list[Mail]:
        words = [w.lower() for w in query.split() if len(w) > 1]
        out: list[Mail] = []
        for account, items in self._inbox():
            for i, item in enumerate(items):
                if i > 2000 or len(out) >= count:  # recent mail only: keeps search fast
                    break
                mail = self._mail(item, account)
                if mail and all(w in f"{mail.sender} {mail.subject} {mail.preview}".lower()
                                for w in words):
                    out.append(mail)
        return sorted(out, key=lambda m: m.received, reverse=True)[:count]

    def _allowed_item(self, entry_id: str):
        item = self.ns.GetItemFromID(entry_id)
        if item.Parent.Store.StoreID not in self._store_ids:
            return None  # belongs to an account Echo isn't allowed to use
        return item

    def get(self, mail_id: str) -> Mail | None:
        try:
            item = self._allowed_item(mail_id)
            return self._mail(item, with_body=True) if item is not None else None
        except Exception:
            # the model may pass the short id shown in lists: find it among recent mail
            for mail in self.recent(200):
                if mail.id.endswith(mail_id):
                    item = self._allowed_item(mail.id)
                    return self._mail(item, mail.account, True) if item is not None else None
        return None

    def send(self, to: str, subject: str, body: str) -> str:
        mail = self.app.CreateItem(OL_MAIL_ITEM)
        mail.To = to
        mail.Subject = subject
        mail.Body = body
        account = self.accounts[0]
        try:  # send from an allowed account, never from whatever Outlook's default is
            mail._oleobj_.Invoke(*(DISPID_SEND_USING_ACCOUNT, 0, 8, 0, account))
        except Exception:
            mail.SendUsingAccount = account
        mail.Send()
        return f"Sent from {account.SmtpAddress} to {to}: {subject}."
