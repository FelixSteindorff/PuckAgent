from __future__ import annotations

import threading
from dataclasses import replace

import pytest
from fakes import PASSWORD, SECRET, Clock, FakeProvider

from puck_tresor.guard import Guard, Refused
from puck_tresor.provider import Entry

SHOP = "https://shop.com/login"


def ask(
    task: str = "t1", site: str = "shop.com", minutes: int = 120
) -> tuple[str, str, int, str, str]:
    return task, site, minutes, PASSWORD, "Puck"


def refused(code: str, call, *args: object) -> None:
    with pytest.raises(Refused) as caught:
        call(*args)
    assert caught.value.code == code


def test_a_login_and_a_code(guard: Guard) -> None:
    grant = guard.open(*ask())
    assert guard.logins(grant, SHOP) == [
        {"id": "shop", "name": "Shop", "username": "me", "has_code": True}
    ]
    assert guard.login(grant, "shop", SHOP) == {"username": "me", "password": SECRET}
    assert guard.code(grant, "shop", SHOP) == {"code": "123456", "seconds": 20}


def test_locked_until_approved(guard: Guard, provider: FakeProvider) -> None:
    assert guard.status() == {"open": False}
    for call in (guard.login, guard.code):
        refused("locked", call, "", "shop", SHOP)
    refused("locked", guard.logins, "x", SHOP)


def test_wrong_site(guard: Guard) -> None:
    grant = guard.open(*ask())
    refused("wrong_site", guard.login, grant, "shop", "https://shop.com.evil.com/")
    refused("wrong_site", guard.code, grant, "shop", "https://evil.com/")
    refused("bad_address", guard.login, grant, "shop", "http://shop.com/")
    refused("wrong_site", guard.logins, grant, "https://evil.com/")


def test_outside_the_collection_looks_like_missing(guard: Guard) -> None:
    grant = guard.open(*ask())
    refused("not_found", guard.login, grant, "bank", SHOP)
    refused("not_found", guard.login, grant, "nothing", SHOP)
    bank = guard.open(*ask(site="bank.com"))
    refused("not_found", guard.login, bank, "bank", "https://bank.com/")
    assert guard.logins(bank, "https://bank.com/") == []


def test_entries_the_owner_keeps_back(guard: Guard, provider: FakeProvider) -> None:
    grant = guard.open(*ask())
    provider.found["shop"] = replace(provider.found["shop"], usable=False)
    refused("not_found", guard.login, grant, "shop", SHOP)
    refused("not_found", guard.code, grant, "shop", SHOP)
    assert guard.logins(grant, SHOP) == []


def test_taken_out_of_the_collection_meanwhile(
    guard: Guard, provider: FakeProvider, clock: Clock
) -> None:
    grant = guard.open(*ask())
    guard.login(grant, "shop", SHOP)
    assert provider.syncs == 1
    clock.minutes(2)
    guard.login(grant, "shop", SHOP)
    assert provider.syncs == 2
    clock.minutes(2)
    provider.offline = True
    refused("unavailable", guard.login, grant, "shop", SHOP)


def test_idle(guard: Guard, provider: FakeProvider, clock: Clock) -> None:
    grant = guard.open(*ask())
    clock.minutes(29)
    guard.login(grant, "shop", SHOP)
    clock.minutes(29)
    # looking does not count as use, and neither does a refusal
    guard.logins(grant, SHOP)
    refused("wrong_site", guard.login, grant, "shop", "https://evil.com/")
    assert guard.status()["locks_in"] == 60
    clock.minutes(1)
    guard.tick()
    assert not provider.is_open
    refused("locked", guard.login, grant, "shop", SHOP)


def test_longest_time_also_in_use(guard: Guard, provider: FakeProvider, clock: Clock) -> None:
    grant = guard.open(*ask(minutes=60))
    for _ in range(3):
        clock.minutes(19)
        guard.login(grant, "shop", SHOP)
    clock.minutes(3)
    # without the ticker having come round
    refused("locked", guard.login, grant, "shop", SHOP)
    assert not provider.is_open


def test_restart_locks(guard: Guard, provider: FakeProvider) -> None:
    grant = guard.open(*ask())
    again = Guard(provider)
    assert not provider.is_open and again.status() == {"open": False}
    refused("locked", again.login, grant, "shop", SHOP)


def test_lock_now(guard: Guard, provider: FakeProvider) -> None:
    grant = guard.open(*ask())
    guard.lock()
    assert not provider.is_open
    refused("locked", guard.login, grant, "shop", SHOP)


def test_one_task_at_a_time(guard: Guard) -> None:
    first = guard.open(*ask("t1"))
    second = guard.open(*ask("t2"))
    refused("locked", guard.login, first, "shop", SHOP)
    assert guard.login(second, "shop", SHOP)["password"] == SECRET
    refused("bad_request", guard.open, *ask(""))


def test_most_uses(guard: Guard, provider: FakeProvider) -> None:
    grant = guard.open(*ask())
    for _ in range(2):
        guard.login(grant, "shop", SHOP)
    for _ in range(3):
        refused("wrong_site", guard.login, grant, "shop", "https://evil.com/")
    refused("limit", guard.login, grant, "shop", SHOP)
    assert not provider.is_open


def test_locked_while_the_entry_is_fetched(
    guard: Guard, provider: FakeProvider, monkeypatch
) -> None:
    grant = guard.open(*ask())
    fetch = provider.entry

    def slow(entry_id: str) -> Entry | None:
        found = fetch(entry_id)
        other = threading.Thread(target=guard.lock)
        other.start()
        other.join(5)
        assert not other.is_alive(), "locking has to work while a call runs"
        return found

    monkeypatch.setattr(provider, "entry", slow)
    refused("locked", guard.login, grant, "shop", SHOP)


@pytest.mark.parametrize("step", ["unlock", "sync"])
def test_locked_while_opening(guard: Guard, provider: FakeProvider, monkeypatch, step: str) -> None:
    real = getattr(provider, step)

    def slow(*args: str) -> None:
        guard.lock()
        provider.is_open = True
        real(*args)

    monkeypatch.setattr(provider, step, slow)
    refused("locked", guard.open, *ask())
    assert not provider.is_open and guard.status() == {"open": False}


def test_nothing_secret_when_printed(guard: Guard, provider: FakeProvider) -> None:
    grant = guard.open(*ask())
    shown = repr((provider.found, provider.code("shop"), guard._grant))
    for secret in (SECRET, "123456", grant):
        assert secret not in shown


def test_wrong_password_and_missing_collection(guard: Guard, provider: FakeProvider) -> None:
    refused("unavailable", guard.open, "t1", "shop.com", 5, "wrong", "Puck")
    refused("unavailable", guard.open, "t1", "shop.com", 5, PASSWORD, "Other")
    assert not provider.is_open


def test_minutes(guard: Guard) -> None:
    for minutes in (0, -1, 121):
        refused("bad_request", guard.open, *ask(minutes=minutes))
    guard.open(*ask(minutes=5))
    assert guard.status()["locks_in"] == 300


def test_approval_for_one_site(guard: Guard, provider: FakeProvider) -> None:
    provider.found["bank"] = replace(provider.found["bank"], collections=frozenset({"puck"}))
    grant = guard.open(*ask())
    assert guard.login(grant, "shop", "https://login.shop.com/")["password"] == SECRET
    refused("wrong_site", guard.login, grant, "bank", "https://bank.com/")
    refused("wrong_site", guard.logins, grant, "https://bank.com/")
    assert guard.running("t1", "login.shop.com") == grant
    assert guard.running("t2", "shop.com") is None and guard.running("t1", "bank.com") is None


def test_what_goes_into_the_history(provider: FakeProvider, clock: Clock) -> None:
    lines: list[tuple[str, dict[str, str]]] = []
    guard = Guard(provider, None, clock, lambda what, **more: lines.append((what, more)))
    grant = guard.open(*ask())
    guard.login(grant, "shop", SHOP)
    refused("wrong_site", guard.login, grant, "shop", "https://evil.com/")
    clock.minutes(30)
    guard.tick()
    assert lines == [
        ("login", {"site": "shop.com", "entry": "Shop"}),
        ("refused", {"why": "wrong_site", "site": "shop.com"}),
        ("locked", {"why": "idle", "site": "shop.com"}),
    ]
