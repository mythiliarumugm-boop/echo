from __future__ import annotations

import datetime as dt
from types import SimpleNamespace as NS

import pytest

from echo.accounts.outlook import OutlookAccount

WHEN = NS(year=2026, month=12, day=7, hour=9, minute=30)


class Items(list):
    def Sort(self, *a):
        pass

    def Restrict(self, q):
        return Items(i for i in self if "UnRead" not in q or i.UnRead)


def mail(entry, subject, store_id, unread=False):
    return NS(Class=43, EntryID=entry, SenderName="Sender", SenderEmailAddress="", Subject=subject,
              ReceivedTime=WHEN, UnRead=unread, Body="body text",
              Parent=NS(Store=NS(StoreID=store_id)))


def store(store_id, mails):
    folders = {6: NS(Items=Items(mails)), 9: NS(Items=Items())}
    return NS(StoreID=store_id, DisplayName=store_id, GetDefaultFolder=lambda n: folders[n])


def outlook(allowed=()):
    umb = store("umb", [mail("E-UMB-1", "CS240 grades", "umb", unread=True)])
    bsu = store("bsu", [mail("E-BSU-1", "Bridgewater housing", "bsu")])
    accounts = [NS(SmtpAddress="Student.Name@umb.edu", DisplayName="UMB", DeliveryStore=umb),
                NS(SmtpAddress="m@student.bridgew.edu", DisplayName="BSU", DeliveryStore=bsu)]
    items = {m.EntryID: m for s in (umb, bsu) for m in s.GetDefaultFolder(6).Items}
    ns = NS(Accounts=accounts, GetItemFromID=lambda i: items[i])
    app = NS(GetNamespace=lambda _: ns)
    return OutlookAccount(app, allowed=allowed)


def test_allow_list_limits_reading_to_one_account():
    o = outlook(["student.name@UMB.edu"])         # case-insensitive
    assert [m.subject for m in o.recent(10)] == ["CS240 grades"]
    assert o.search("housing") == []


def test_other_accounts_mail_cannot_be_opened_even_by_exact_id():
    o = outlook(["student.name@umb.edu"])
    assert o.get("E-BSU-1") is None
    assert o.get("E-UMB-1").subject == "CS240 grades"


def test_empty_allow_list_means_all_accounts():
    o = outlook()
    assert sorted(m.subject for m in o.recent(10)) == ["Bridgewater housing", "CS240 grades"]


def test_unknown_allowed_account_is_an_error():
    with pytest.raises(ValueError):
        outlook(["someone@else.com"])


def test_unread_only():
    o = outlook()
    assert [m.subject for m in o.recent(10, unread_only=True)] == ["CS240 grades"]
    assert o.recent(10)[0].received == dt.datetime(2026, 12, 7, 9, 30)
