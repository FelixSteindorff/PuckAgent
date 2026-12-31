"""Who has the password vault can have its PIN, passkeys and phones confirm buying and deleting."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from puck_proof.box import CONFIRM, TRESOR, Store, b64
from puck_proof.people import step_message

from nanomuse.config import Settings
from nanomuse.confirm import request_reset
from nanomuse.llm import MockLLM
from nanomuse.server.service import MuseService
from nanomuse.tresor import Tresor, TresorKey
from tests.test_confirm import Device, World, pin, seal

ROOT = Path(__file__).parents[1] / "tresor"
VAULT_PIN = "olive-52"


class Vault:
    """The guard itself (tresor/puck_tresor), with a pretended password manager behind it."""

    def __init__(self, folder: Path) -> None:
        # a package of its own in its own container: only its code is used here
        from fakes import Clock, FakeProvider
        from person import Person
        from puck_tresor.desk import Desk
        from puck_tresor.guard import Guard, Refused
        from puck_tresor.pair import new_code
        from puck_tresor.server import CALLS

        clock, store = Clock(), Store(folder, b"k" * 40)
        self.desk = Desk(store, FakeProvider(), lambda *a, **k: Guard(*a, clock=clock, **k))
        self.desk.now = clock
        self.person = Person(self.desk.public()["key"], self.desk.person)
        self.person.pair(new_code(store, clock()))
        self.person.change("pin", pin=VAULT_PIN)
        self.away, self.calls, self.refused = False, dict(CALLS), Refused
        self.asked: list[str] = []
        self.sent: list[dict[str, Any]] = []

    def answer(self, request: httpx.Request) -> httpx.Response:
        name = request.url.path
        if self.away:
            raise httpx.ConnectError("away")
        self.asked.append(name)
        if name not in self.calls:
            return httpx.Response(404, json={"error": "not_found"})
        self.sent.append(json.loads(request.content))
        try:
            return httpx.Response(200, json=self.calls[name](self.desk, self.sent[-1]))
        except self.refused as exc:
            return httpx.Response(403, json={"error": exc.code})

    def client(self) -> Tresor:
        return Tresor(TresorKey("http://guard", "t" * 40), httpx.MockTransport(self.answer))


@pytest.fixture()
def vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Vault:
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    (tmp_path / "vault").mkdir()
    made = Vault(tmp_path / "vault")
    for name in ("fakes", "person"):
        monkeypatch.delitem(sys.modules, name)
    return made


@pytest.fixture()
def world(tmp_path: Path, vault: Vault) -> World:
    world = World(tmp_path)
    world.confirm.tresor = vault.client()
    return world


Proof = Callable[[str], dict[str, Any]]


def with_vault(vault: Vault, client: str | None = None, **proof: Any) -> Proof:
    """A proof as a device makes it: sealed for the guard, for this text."""

    def made(details: str) -> dict[str, Any]:
        about = b64(hashlib.sha256(step_message(details)).digest())
        who = vault.person.client if client is None else client
        given = proof or {"kind": "pin", "pin": VAULT_PIN}
        body = {"client": who, "about": about, "proof": given}
        return {"kind": "tresor", "sealed": seal(vault.desk.public()["key"], body, CONFIRM)[0]}

    return made


def confirm(world: World, proof: Proof | dict[str, Any], card: str = "c1") -> dict[str, Any]:
    shown = world.call("step", id=card)
    given = proof(shown["details"]) if callable(proof) else proof
    return world.call("confirm", id=card, nonce=shown["nonce"], proof=given)


def use(world: World, vault: Vault) -> None:
    assert world.change(with_vault(vault), what="tresor")["active"] is True


def test_the_vault_confirms_a_step(world: World, vault: Vault) -> None:
    # nothing is taken over by itself
    assert world.call("state")["active"] is False
    use(world, vault)
    state = world.call("state")
    assert state["pin"] and state["tresor"] == vault.desk.public()
    assert world.said == [("on", "tresor")]
    assert confirm(world, with_vault(vault)) == {"confirmed": True}
    assert world.yes == [("c1", "PIN")]
    # Puck passed on what it could not read, and the vault stayed closed
    assert VAULT_PIN not in json.dumps(vault.sent)
    assert not vault.desk.guard.status()["open"]
    # it holds over a restart
    world.start()
    world.confirm.tresor = vault.client()
    assert confirm(world, with_vault(vault), "c2") == {"confirmed": True}


def test_a_passkey_and_a_phone_of_the_vault(world: World, vault: Vault) -> None:
    from tests.test_confirm import ORIGIN

    passkey, phone = Device(), Device()
    challenge = vault.person.change("passkey_new")["challenge"]
    vault.person.change("passkey", name="Laptop", **passkey.made(challenge))
    phone.id = vault.person.change("device", name="Phone", key=phone.key)["devices"][-1]["id"]
    use(world, vault)
    state = world.call("state")
    assert [p["name"] for p in state["passkeys"]] == ["Laptop"]
    assert [d["id"] for d in state["devices"]] == [phone.id]
    # neither is guessed at, so neither needs the word of a connected browser
    by = lambda details: with_vault(vault, "", **passkey.passkey(details, ORIGIN))(details)  # noqa: E731
    assert confirm(world, by) == {"confirmed": True}
    by = lambda details: with_vault(vault, "", **phone.proof(details))(details)  # noqa: E731
    assert confirm(world, by, "c2") == {"confirmed": True}
    assert world.yes == [("c1", "Laptop"), ("c2", "Phone")]


def test_what_the_vault_does_not_confirm(world: World, vault: Vault) -> None:
    use(world, vault)
    # nothing of this server's own counts, and nothing that was not sealed for the guard
    for bad in (pin(VAULT_PIN), pin(), None, {"kind": "tresor"}, {"kind": "tresor", "sealed": 1}):
        assert confirm(world, bad)["error"] == "not_confirmed"  # type: ignore[arg-type]
    # one for another text, one with the vault's own label, one from a browser it does not know
    other = with_vault(vault)(world.call("step", id="c2")["details"])
    assert confirm(world, other)["error"] == "not_confirmed"
    body = {"client": vault.person.client, "proof": {"kind": "pin", "pin": VAULT_PIN}}
    foreign = seal(vault.desk.public()["key"], body, TRESOR)[0]
    assert confirm(world, {"kind": "tresor", "sealed": foreign})["error"] == "not_confirmed"
    assert confirm(world, with_vault(vault, "stranger"))["error"] == "code_needed"
    assert vault.desk.keys.tries_left() == 5
    assert confirm(world, with_vault(vault, kind="pin", pin="wrong-1")) == {
        "error": "wrong_pin",
        "left": 4,
    }
    # a good one is good once
    shown = world.call("step", id="c1")
    proof = with_vault(vault)(shown["details"])
    call = {"id": "c1", "nonce": shown["nonce"], "proof": proof}
    assert world.call("confirm", **call) == {"confirmed": True}
    assert world.call("confirm", **call)["error"] == "too_late"
    assert len(world.yes) == 1


def test_a_vault_that_is_away_confirms_nothing(world: World, vault: Vault) -> None:
    use(world, vault)
    ready = with_vault(vault)
    vault.away = True
    assert world.confirm.active
    state = world.call("state")
    assert state["active"] and not state["pin"] and state["tresor_error"] == "tresor_away"
    assert confirm(world, ready)["error"] == "tresor_away"
    assert world.change(ready, what="remove", kind="tresor")["error"] == "tresor_away"
    vault.away = False
    # the container is gone from this server
    world.start()
    assert world.confirm.active and confirm(world, ready)["error"] == "tresor_away"
    assert world.yes == []
    # the way back on the machine
    assert request_reset(world.folder)
    world.start()
    assert not world.confirm.active


def test_another_guard_in_its_place(world: World, vault: Vault, tmp_path: Path) -> None:
    use(world, vault)
    calls = vault.calls
    vault.calls = {**calls, "/v1/means": lambda d, b: {**calls["/v1/means"](d, b), "key": "other"}}
    state = world.call("state")
    assert state["tresor_error"] == "tresor_changed" and state["active"] and not state["pin"]


def test_changing_to_the_vault_and_back(world: World, vault: Vault) -> None:
    world.set_pin()
    # it takes what is there already: a stolen token cannot put a vault in its place
    for bad in (None, pin("wrong-1"), with_vault(vault)):
        assert "error" in world.change(bad, what="tresor")
    assert world.change(pin(), what="tresor")["tresor"] == vault.desk.public()
    kept = json.loads((world.folder / "confirm.json").read_text())
    assert kept["pin"] is None and kept["devices"] == []
    # one set of means: those are changed where they are kept
    for wish in ({"what": "pin", "pin": "new-pin-7"}, {"what": "tresor"}):
        assert world.change(with_vault(vault), **wish) == {"error": "in_tresor"}
    for bad in (None, pin(), with_vault(vault, kind="pin", pin="wrong-1")):
        assert "error" in world.change(bad, what="remove", kind="tresor")
    assert world.call("state")["active"]
    assert world.change(with_vault(vault), what="remove", kind="tresor")["active"] is False
    assert [what for what, _ in world.said] == ["on", "changed", "off"]
    assert world.change(None, what="remove", kind="tresor") == {"error": "too_late"}


def test_the_first_setup_needs_a_proof_of_the_vault(world: World, vault: Vault) -> None:
    for bad in (None, pin(), with_vault(vault, kind="pin", pin="wrong-1")):
        assert "error" in world.change(bad, what="tresor")
    assert world.call("begin", what="tresor")["means"]["pin"] is True
    assert not world.confirm.active
    vault.person.change("remove", kind="pin", id="")
    assert world.call("begin", what="tresor") == {"error": "tresor_empty"}
    # a guard from before this
    vault.calls.pop("/v1/means")
    assert world.call("begin", what="tresor") == {"error": "tresor_old"}
    world.confirm.tresor = None
    assert world.call("begin", what="tresor") == {"error": "tresor_away"}


def test_the_server_hands_it_the_guard(settings: Settings) -> None:
    svc = MuseService(settings, llm=MockLLM([]))
    assert svc.confirm.tresor is None
    svc.use_tresor(TresorKey("http://guard", "t" * 40))
    assert svc.confirm.tresor is svc.tresor is not None


def test_two_proofs_for_one_text(world: World, vault: Vault) -> None:
    """Two proofs for one text at the same time confirm it once."""
    use(world, vault)
    shown = world.call("step", id="c1")

    async def both() -> list[Any]:
        key = world.confirm.public()["key"]
        one = {"call": "confirm", "id": "c1", "nonce": shown["nonce"]}
        sent = [
            seal(key, {**one, "proof": with_vault(vault)(shown["details"])})[0] for _ in range(2)
        ]
        return await asyncio.gather(*(world.confirm.person(m) for m in sent))

    asyncio.run(both())
    assert len(world.yes) == 1
