"""New mail and changed events as they happen: the bell, the comparison, the hand-over."""

from __future__ import annotations

import imaplib
import socket
import threading
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from nanomuse.calendar.changes import compare, snapshot
from nanomuse.calendar.ics import parse_ics
from nanomuse.config import EmailSettings, MailboxSettings
from nanomuse.prompts import WATCH_TEXTS, watch_text
from nanomuse.server.arrivals import Arrivals
from nanomuse.tools.email_tool import ReadEmails, SendEmail, scrub_email_secrets
from nanomuse.triggers import NewMail, TriggerStore
from nanomuse.triggers.idle import InboxBell

NOW = datetime.now(UTC).replace(microsecond=0)


def _ics(start: datetime, title: str = "Dentist", extra: str = "", uid: str = "u1") -> str:
    end = start + timedelta(hours=1)
    return (
        f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:{uid}\r\n"
        f"DTSTART:{start:%Y%m%dT%H%M%SZ}\r\nDTEND:{end:%Y%m%dT%H%M%SZ}\r\n"
        f"SUMMARY:{title}\r\n{extra}END:VEVENT\r\nEND:VCALENDAR\r\n"
    )


def _seen(text: str) -> dict[str, Any]:
    return snapshot(parse_ics(text, UTC, "Home"), NOW)


OTHER = _ics(NOW + timedelta(days=9), "Other", uid="other")


def _texts(old: str, new: str, own: tuple[str, ...] = ()) -> list[str]:
    return [c.text for c in compare("Home", _seen(old + OTHER), _seen(new + OTHER), NOW, own)]


def test_changes_are_told_in_words():
    at = NOW + timedelta(days=3)
    (added,) = _texts("", _ics(at, extra="ORGANIZER;CN=Practice:mailto:p@example.com\r\n"))
    assert added.startswith("New event") and "Invitation from: Practice" in added
    (moved,) = _texts(_ics(at), _ics(at + timedelta(hours=2)))
    assert "Before: Dentist" in moved and "Now: Dentist" in moved and "No invitation" in moved
    (gone,) = _texts(_ics(at), "")
    assert gone.startswith("Event deleted")
    (off,) = _texts(_ics(at), _ics(at, extra="STATUS:CANCELLED\r\n"))
    assert "called off" in off
    weekly = "RRULE:FREQ=WEEKLY\r\n"
    skipped = f"EXDATE:{at + timedelta(days=7):%Y%m%dT%H%M%SZ}\r\n"
    (series,) = _texts(_ics(at, extra=weekly), _ics(at, extra=weekly + skipped))
    assert "not on " in series


def test_what_is_no_change():
    at, past = NOW + timedelta(days=3), NOW - timedelta(days=9)
    assert _texts(_ics(at), _ics(at, extra="SEQUENCE:4\r\nSTATUS:CONFIRMED\r\n")) == []
    assert _texts("", _ics(past)) == [] and _texts(_ics(past), "") == []
    # made by the agent itself a moment ago
    assert _texts("", _ics(at), own=("u1",)) == []
    # an old event that only came into the window that is read
    old = f"LAST-MODIFIED:{NOW - timedelta(days=90):%Y%m%dT%H%M%SZ}\r\n"
    assert _texts("", _ics(at, extra=old)) == []
    # a series that began long ago is still ahead of us
    weekly = "RRULE:FREQ=WEEKLY\r\n"
    assert len(_texts(_ics(past, extra=weekly), "")) == 1
    # a calendar that is empty all of a sudden is a server's trouble
    assert compare("Home", _seen(_ics(at)), {}, NOW) == []


# -------------------------------------------------------------------------------- the bell
class _IdleServer(threading.Thread):
    """Says a line during the first IDLE, then keeps quiet."""

    def __init__(self, idle: bool = True):
        super().__init__(daemon=True)
        self.idle, self.commands = idle, []
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.speak = threading.Event()

    def run(self) -> None:
        conn, _ = self.sock.accept()
        lines = conn.makefile("rb")
        conn.sendall(b"* OK ready\r\n")
        for raw in lines:
            tag, _, command = raw.decode().strip().partition(" ")
            self.commands.append(command.split(" ")[0])
            name = command.upper().split(" ")[0]
            if name == "CAPABILITY":
                conn.sendall(b"* CAPABILITY IMAP4REV1" + (b" IDLE" if self.idle else b"") + b"\r\n")
            elif name == "EXAMINE":
                conn.sendall(b"* 3 EXISTS\r\n")
            elif name == "IDLE":
                conn.sendall(b"+ idling\r\n")
                if self.commands.count("IDLE") == 1:
                    self.speak.wait(5)
                    conn.sendall(b"* 4 EXISTS\r\n")
                if not lines.readline():
                    return
            conn.sendall(f"{tag} OK done\r\n".encode())
            if name == "LOGOUT":
                return


def _wait(check: Any) -> None:
    end = time.monotonic() + 5
    while not check():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


@pytest.fixture
def plain_imap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        imaplib, "IMAP4_SSL", lambda h, p, timeout=None: imaplib.IMAP4(h, p, timeout=timeout)
    )


def test_the_bell_rings_when_mail_arrives_and_stops(plain_imap: None):
    server, rings = _IdleServer(), []
    server.start()
    bell = InboxBell("127.0.0.1", server.port, "me", "pw", lambda: rings.append(1))
    bell.start()
    _wait(lambda: "IDLE" in server.commands)
    assert len(rings) == 1 and bell.live  # once on connecting: something may have come before
    server.speak.set()
    _wait(lambda: len(rings) == 2)
    _wait(lambda: server.commands.count("IDLE") == 2)
    bell.stop()
    bell._thread.join(5)
    assert not bell._thread.is_alive() and not bell.live


def test_a_server_that_cannot_ring_is_left_to_the_poll(plain_imap: None):
    server, rings = _IdleServer(idle=False), []
    server.start()
    bell = InboxBell("127.0.0.1", server.port, "me", "pw", lambda: rings.append(1))
    bell.start()
    bell._thread.join(5)
    assert not bell._thread.is_alive() and rings == [] and not bell.live


# -------------------------------------------------------------------------------- hand-over
class _Service:
    def __init__(self, tmp_path: Any):
        self.quiet = False
        self.fired: list[dict[str, Any]] = []
        self.data_dir = tmp_path
        self.app = SimpleNamespace(
            triggers=TriggerStore(tmp_path / "t.db"),
            sources=SimpleNamespace(automatic=lambda _source: True),
        )
        self.profile = SimpleNamespace(in_quiet_hours=lambda: self.quiet)
        self.settings = SimpleNamespace(triggers=SimpleNamespace(watch_wait_seconds=20))

    def _push_words(self, english: str, german: str) -> str:
        return english

    def fire_trigger(self, trigger_id: str, **kw: Any) -> None:
        self.fired.append({"id": trigger_id, **kw})


def test_what_comes_in_together_is_one_run(tmp_path: Any, monkeypatch: pytest.MonkeyPatch):
    service = _Service(tmp_path)
    arrivals = Arrivals(service)  # type: ignore[arg-type]
    watch = service.app.triggers.create("watch", "only what matters")
    clock = [1000.0]
    monkeypatch.setattr("nanomuse.server.arrivals.time.time", lambda: clock[0])
    letter = NewMail(1, "Practice <p@example.com>", "Your code", "", "Your code is:\n\n 482 913\n")
    arrivals.mail(watch, "Work", letter, "a:1")
    arrivals.mail(watch, "Work", letter, "a:1")  # the same mail again
    arrivals.hand_over()
    assert service.fired == []  # more may be coming
    clock[0] += 19
    arrivals._add(watch, "event", "Dentist", "Event changed", "c:1")
    clock[0] += 19
    arrivals.hand_over()
    assert service.fired == []
    service.quiet = True
    clock[0] += 100
    arrivals.hand_over()
    assert service.fired == []  # kept through the quiet hours, and on disk
    service.quiet = False
    Arrivals(service).hand_over()  # type: ignore[arg-type]
    (run,) = service.fired
    assert run["label"] == "1 new mail · 1 calendar change"
    assert "“Work”" in run["context"] and "Event changed" in run["context"]
    assert "482" not in run["context"]
    arrivals.hand_over()
    assert len(service.fired) == 1

    # things that keep coming do not hold the first ones back for ever; eight in one run
    for n in range(12):
        arrivals._add(watch, "mail", f"m{n}", "x" * 3000, f"m:{n}")
        clock[0] += 17
    arrivals.hand_over()
    assert len(service.fired) == 2 and service.fired[1]["label"] == "8 new mails"
    assert len(service.fired[1]["context"]) < 6000
    # switched off: what still waits is dropped
    service.app.triggers.cancel(watch.id)
    arrivals.hand_over()
    assert arrivals._waiting() == [] and len(service.fired) == 2


async def test_mail_that_came_while_everything_was_paused_is_not_told_afterwards(tmp_path: Any):
    service = _Service(tmp_path)
    arrivals, store = Arrivals(service), service.app.triggers  # type: ignore[arg-type]
    watch = store.create("watch", "only what matters")
    store.set_meta("mail_uid:imap.example.com:abc", "41")
    store.set_paused(watch.id, True)
    arrivals._tune_bells = lambda boxes: None  # type: ignore[method-assign]
    await arrivals._mail()
    # no mark: the next look only notes where the inbox stands
    assert store.get_meta("mail_uid:imap.example.com:abc") == ""


def test_the_usual_instruction_comes_in_the_persons_language():
    assert watch_text("de") == watch_text("German") == WATCH_TEXTS["de"]
    assert watch_text("zh-CN") == WATCH_TEXTS["zh"] and watch_text("ja") == WATCH_TEXTS["ja"]
    assert watch_text("") == watch_text("fr") == WATCH_TEXTS["en"]
    # an aim and the limits, not a list of cases
    assert all(len(text) < 700 and text.count("\n") == 2 for text in WATCH_TEXTS.values())


def test_codes_are_hidden_in_german_mails_too():
    assert "482913" not in scrub_email_secrets("Ihr Sicherheitscode lautet 482913.")
    # a word of six letters is not the code: it used to be hidden in the code's place
    assert "482913" not in scrub_email_secrets("Your security code for GitHub is 482913.")
    assert "482 913" not in scrub_email_secrets("Dein Bestätigungscode:\n\n  482 913\n\nGruß")
    assert "2027" in scrub_email_secrets("Die Praxis zieht um.\n\n2027\n")


# -------------------------------------------------------------------------------- mailboxes
def _boxes() -> EmailSettings:
    return EmailSettings(
        enabled=True,
        imap_host="imap.one",
        smtp_host="smtp.one",
        address="me@one.example",
        password="x",
        more=[
            MailboxSettings(
                name="Work",
                imap_host="imap.two",
                smtp_host="smtp.two",
                address="me@two.example",
                password="y",
            )
        ],
    )


async def test_mail_is_read_from_and_sent_with_the_named_mailbox(monkeypatch: pytest.MonkeyPatch):
    settings = _boxes()
    send = SendEmail(settings=settings)
    first = send.assess({"to": "a@example.com", "subject": "s", "body": "b"})
    assert first.egress_target == "smtp.one" and "from=me@one.example" in first.summary
    work = send.assess({"to": "a@example.com", "subject": "s", "body": "b", "account": "work"})
    assert work.egress_target == "smtp.two" and "from=Work" in work.summary
    refused = await send.execute(to="a@example.com", subject="s", body="b", account="nobody")
    assert refused.error and "me@one.example, Work" in refused.error

    asked: list[str] = []

    def no_server(host: str, port: int, timeout: float | None = None) -> None:
        asked.append(host)
        raise OSError("down")

    monkeypatch.setattr(imaplib, "IMAP4_SSL", no_server)
    read = ReadEmails(settings=settings)
    both = await read.execute()
    assert sorted(asked) == ["imap.one", "imap.two"] and "Mailbox Work" in str(both.error)
    asked.clear()
    await read.execute(account="Work")
    assert asked == ["imap.two"]
    settings.enabled = False
    assert [b.name for b in settings.mailboxes()] == ["Work"]
