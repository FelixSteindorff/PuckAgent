from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path

import pytest
from fakes import PASSWORD, SERVER, Clock, FakeProvider
from person import Person

from puck_proof.box import Store
from puck_tresor.desk import Desk
from puck_tresor.guard import Guard, Limits
from puck_tresor.pair import new_code


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def guard(provider: FakeProvider, clock: Clock) -> Guard:
    return Guard(provider, Limits(max_uses=5), clock)


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path, b"k" * 40)


@pytest.fixture
def start(store: Store, provider: FakeProvider, clock: Clock) -> Callable[[], Desk]:
    """Starts the guard, again too."""
    return lambda: Desk(store, provider, partial(Guard, clock=clock), per_day=4, now=clock)


@pytest.fixture
def desk(start: Callable[[], Desk]) -> Iterator[Desk]:
    yield start()
    assert threading.active_count() < 20


@pytest.fixture
def person(desk: Desk, store: Store, clock: Clock) -> Person:
    """With the account, the collection and a PIN set up, as somebody does it in the web app."""
    person = Person(desk.public()["key"], desk.person)
    person.pair(new_code(store, clock()))
    person.change("account", server=SERVER, email="puck@example.org", password=PASSWORD)
    person.change("collection", id="puck")
    assert person.change("pin", pin=PIN)["missing"] == ""
    return person


PIN = "482913"
