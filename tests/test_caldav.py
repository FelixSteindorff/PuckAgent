"""Calendar accounts: found, read, written and taken back, against a small CalDAV server."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest

from nanomuse.calendar import CalendarFeeds
from nanomuse.calendar.caldav import CalDavAccount, CalDavError, _same_house, edit_ics, short_id
from nanomuse.config import CalendarSettings
from nanomuse.schema import RiskLevel
from nanomuse.tools.calendar_tool import Calendar

HOST = "https://dav.example.org"
TOMORROW = datetime.now() + timedelta(days=1)
EVENT = (
    "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:one@x\r\nSEQUENCE:2\r\n"
    f"DTSTART:{TOMORROW:%Y%m%d}T100000Z\r\nDTEND:{TOMORROW:%Y%m%d}T110000Z\r\n"
    "SUMMARY:Dentist\\, late\r\nATTENDEE;CN=Ada:mailto:ada@example.org\r\n"
    "BEGIN:VALARM\r\nACTION:DISPLAY\r\nDESCRIPTION:Bell\r\nTRIGGER:-PT15M\r\nEND:VALARM\r\n"
    "END:VEVENT\r\nEND:VCALENDAR\r\n"
)


class Server:
    def __init__(self) -> None:
        self.files = {"/cal/home/one.ics": EVENT}
        self.rev = 1
        self.names_version = True

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, body = request.url.path, request.content.decode()
        if not request.headers.get("authorization", "").startswith("Basic "):
            return httpx.Response(401)

        def multi(rows: str) -> httpx.Response:
            return httpx.Response(
                207,
                text=f'<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">{rows}</d:multistatus>',
            )

        if request.method == "PROPFIND":
            if "current-user-principal" in body:
                return multi(
                    "<d:response><d:href>/</d:href><d:propstat><d:prop><d:current-user-principal>"
                    "<d:href>/me/</d:href></d:current-user-principal></d:prop></d:propstat></d:response>"
                )
            if "calendar-home-set" in body:
                return multi(
                    "<d:response><d:href>/me/</d:href><d:propstat><d:prop><c:calendar-home-set>"
                    "<d:href>/cal/</d:href></c:calendar-home-set></d:prop></d:propstat></d:response>"
                )

            def row(slug: str, name: str, kind: str, right: str) -> str:
                return (
                    f"<d:response><d:href>/cal/{slug}/</d:href><d:propstat><d:prop><d:displayname>{name}"
                    "</d:displayname><d:resourcetype><d:collection/><c:calendar/></d:resourcetype>"
                    f"<d:current-user-privilege-set><d:privilege><d:{right}/></d:privilege>"
                    "</d:current-user-privilege-set><c:supported-calendar-component-set>"
                    f'<c:comp name="{kind}"/></c:supported-calendar-component-set></d:prop></d:propstat></d:response>'
                )

            return multi(
                row("holidays", "Holidays", "VEVENT", "read")
                + row("home", "Home", "VEVENT", "write")
                + row("todo", "Tasks", "VTODO", "write")
            )
        if request.method == "REPORT":
            rows = "".join(
                f"<d:response><d:href>{p}</d:href><d:propstat><d:prop><d:getetag>{self.rev}</d:getetag>"
                f"<c:calendar-data>{t}</c:calendar-data></d:prop></d:propstat></d:response>"
                for p, t in self.files.items()
                if p.startswith(path)
            )
            return multi(rows)
        if request.method == "GET":
            if path not in self.files:
                return httpx.Response(404)
            return httpx.Response(200, text=self.files[path], headers={"etag": str(self.rev)})
        if request.headers.get("if-match") not in (None, str(self.rev)):
            return httpx.Response(412)
        if request.headers.get("if-none-match") == "*" and path in self.files:
            return httpx.Response(412)
        self.rev += 1
        if request.method == "PUT":
            self.files[path] = body
            return httpx.Response(
                201, headers={"etag": str(self.rev)} if self.names_version else {}
            )
        return httpx.Response(204 if self.files.pop(path, None) else 404)


@pytest.fixture
def server() -> Server:
    return Server()


@pytest.fixture
def tool(server: Server, tmp_path: Path) -> Calendar:
    settings = CalendarSettings.model_validate(
        {"enabled": True, "feeds": [{"name": "Mine", "url": HOST, "user": "me", "password": "pw"}]}
    )
    feeds = CalendarFeeds(settings, cache_file=tmp_path / "calendar-cache.json")
    feeds.accounts()[0].transport = httpx.MockTransport(server)
    return Calendar(feeds=feeds, workspace=tmp_path)


async def test_an_event_is_added_changed_deleted_and_taken_back(tool: Calendar, server: Server):
    day = f"{TOMORROW:%Y-%m-%d}"
    agenda = await tool.execute("agenda", day="tomorrow")
    known = short_id("one@x")
    assert "Dentist, late" in agenda.output and f"(id {known})" in agenda.output

    added = await tool.execute("add", title="Tea; with Ada", start=f"{day} 15:00")
    assert "to Home" in added.output and len(server.files) == 2
    found = await tool.execute("search", query="tea")
    new = re.search(r"\(id (\w{8})\)", found.output)
    assert new and "Tea; with Ada" in found.output
    assert "Taken back: added" in (await tool.execute("undo")).output and len(server.files) == 1

    await tool.execute(
        "change", id=known, title="Dentist", start=f"{day} 16:00", duration_minutes=30
    )
    text = server.files["/cal/home/one.ics"]
    assert "SUMMARY:Dentist\r\n" in text and "SEQUENCE:3" in text
    # guests and the alarm stay as they were
    assert "ATTENDEE;CN=Ada" in text and "DESCRIPTION:Bell" in text and text.count("DTSTART") == 1

    gone = await tool.execute("delete", id=known)
    assert "Deleted “Dentist”" in gone.output and server.files == {}
    await tool.execute("undo")
    assert "SUMMARY:Dentist\r\n" in server.files["/cal/home/one.ics"]
    await tool.execute("undo")
    assert server.files["/cal/home/one.ics"] == EVENT
    assert "no change" in str((await tool.execute("undo")).error)


async def test_what_cannot_be_done_is_said(tool: Calendar, server: Server):
    day = f"{TOMORROW:%Y-%m-%d}"
    refused = await tool.execute("add", title="x", start=day, calendar="Holidays")
    assert "there are: Home" in str(refused.error)
    assert "no event" in str((await tool.execute("delete", id="ffffffff")).error)
    assert "needs the event's id" in str((await tool.execute("change", title="x")).error)
    server.files["/cal/home/one.ics"] = EVENT.replace("SEQUENCE:2", "RRULE:FREQ=DAILY")
    moved = await tool.execute("change", id=short_id("one@x"), start=f"{day} 16:00")
    assert "repeats" in str(moved.error)


async def test_a_change_made_elsewhere_is_not_overwritten(server: Server):
    account = CalDavAccount("Mine", HOST, "me", "pw", transport=httpx.MockTransport(server))
    item = await account.item(short_id("one@x"))
    server.rev += 1
    with pytest.raises(CalDavError, match="changed elsewhere"):
        await account._put(item.url, item.text, **{"If-Match": item.etag})


PLACE = "/cal/home/one.ics"


@pytest.mark.parametrize("names_version", (True, False))
async def test_undo_never_overwrites_what_was_changed_elsewhere(
    tool: Calendar, server: Server, names_version: bool
):
    server.names_version = names_version
    known = short_id("one@x")
    await tool.execute("change", id=known, title="Dentist")
    ours = server.files[PLACE]
    server.files[PLACE], server.rev = ours.replace("SUMMARY:Dentist", "SUMMARY:Surgery"), 90
    refused = str((await tool.execute("undo")).error)
    assert "SUMMARY:Surgery" in server.files[PLACE]
    assert "now: “SUMMARY:Surgery”" in refused and "no longer there: “SUMMARY:Dentist”" in refused

    # the server or another app only touched it: that is no change of anybody's
    server.files[PLACE], server.rev = ours + "", 91
    server.files[PLACE] = ours.replace("SEQUENCE:3", "SEQUENCE:9\r\nX-SEEN:1")
    assert (await tool.execute("undo")).error is None and server.files[PLACE] == EVENT


async def test_undo_of_what_is_gone_or_back_again(tool: Calendar, server: Server):
    known = short_id("one@x")
    await tool.execute("change", id=known, title="Dentist")
    server.files.clear()  # deleted elsewhere: what stood there before comes back
    assert (await tool.execute("undo")).error is None and server.files[PLACE] == EVENT
    await tool.execute("delete", id=known)
    server.files[PLACE] = EVENT.replace("Dentist", "Somebody's")
    assert "one again" in str((await tool.execute("undo")).error)
    assert "Somebody's" in server.files[PLACE]


async def test_one_change_further_back_is_taken_back_by_its_id(tool: Calendar, server: Server):
    known = short_id("one@x")
    await tool.execute("change", id=known, title="Dentist")
    await tool.execute("add", title="Tea", start=f"{TOMORROW:%Y-%m-%d} 15:00")
    assert "changed" in (await tool.execute("undo", id=known)).output
    assert server.files[PLACE] == EVENT and len(server.files) == 2
    assert "no change" in str((await tool.execute("undo", id=known)).error)


async def test_a_change_from_before_the_versions_were_kept(tool: Calendar, server: Server):
    account = tool.feeds.accounts()[0]
    old = {"at": 1.0, "what": "changed “x”", "url": f"{HOST}{PLACE}"}
    account._store([{**old, "before": EVENT.replace("late", "early")}])
    assert "nobody can tell" in str((await tool.execute("undo")).error)
    assert server.files[PLACE] == EVENT
    account._store([{**old, "what": "deleted “x”", "before": EVENT}])
    server.files.clear()
    assert (await tool.execute("undo")).error is None and server.files[PLACE] == EVENT


def test_only_a_sibling_host_gets_the_password():
    assert _same_house("https://caldav.icloud.com", "https://p42-caldav.icloud.com/1/")
    assert _same_house("https://caldav.icloud.com", "https://p42-caldav.icloud.com:443/1/")
    assert not _same_house("https://caldav.icloud.com", "https://p42-caldav.icloud.com:8443/")
    assert not _same_house("https://caldav.icloud.com", "http://caldav.icloud.com/")
    assert not _same_house("https://caldav.icloud.com", "https://icloud.com.evil.org/")
    assert not _same_house("https://example.org", "https://other.org/")


def test_editing_keeps_an_exception_of_a_series():
    series = EVENT.replace(
        "END:VCALENDAR",
        f"BEGIN:VEVENT\r\nUID:one@x\r\nRECURRENCE-ID:{TOMORROW:%Y%m%d}T100000Z\r\nSUMMARY:Moved\r\nEND:VEVENT\r\nEND:VCALENDAR",
    )
    out = edit_ics(series, {"SUMMARY": "New", "LOCATION": None})
    assert "SUMMARY:New" in out and "SUMMARY:Moved" in out


def test_deleting_asks_first(tool: Calendar):
    assert tool.assess({"action": "delete", "id": "x"}).risk is RiskLevel.SENSITIVE
    assert tool.assess({"action": "add", "title": "x"}).risk is RiskLevel.MODERATE
