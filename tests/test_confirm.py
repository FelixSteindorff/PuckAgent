"""Buying and deleting for good take a proof once it is set up, on every way a yes can come."""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from puck_proof.box import CONFIRM, TRESOR, b64, derive, public_bytes, unb64
from puck_proof.people import message, step_message

from nanomuse import confirm as confirm_module
from nanomuse import connector_access
from nanomuse.channels.manager import ChannelManager
from nanomuse.config import MCPServerSettings, Settings
from nanomuse.confirm import Confirm, ConfirmNeeded, Ticket, request_reset
from nanomuse.hub.service import HubService
from nanomuse.llm import MockLLM
from nanomuse.permissions import Kind, amount_said, confirmed_by_hand, loses_theirs, names_a_loss
from nanomuse.phone.screen import Screen
from nanomuse.schema import Function, LLMResponse, RiskLevel, ToolCall, ToolResult
from nanomuse.server import create_app
from nanomuse.server.ask_note import Refused
from nanomuse.server.service import MuseService
from nanomuse.tools.base import BaseTool, CallAssessment
from nanomuse.tools.phone_data import PhoneData
from nanomuse.tools.surface import on_keyboard
from tests.test_server import events_of, wait_for, wait_idle

PIN = "83-tulip"
ORIGIN = "https://puck.example.org"


# ---------------------------------------------------------------------------- a device
def seal(public: str, body: dict[str, Any], label: bytes = CONFIRM) -> tuple[dict[str, str], Any]:
    server, mine = unb64(public), ec.generate_private_key(ec.SECP256R1())
    sender = public_bytes(mine.public_key())
    shared = mine.exchange(
        ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), server)
    )
    there, back = derive(shared, "", sender, server, label)
    nonce = os.urandom(12)
    data = there.encrypt(nonce, json.dumps(body).encode(), None)
    return {"key": b64(sender), "nonce": b64(nonce), "data": b64(data)}, back


def opened(answer: dict[str, str], back: Any) -> dict[str, Any]:
    return json.loads(back.decrypt(unb64(answer["nonce"]), unb64(answer["data"]), None))


class Device:
    """A paired app's key, or a passkey."""

    def __init__(self) -> None:
        self.private = ec.generate_private_key(ec.SECP256R1())
        self.credential = b64(os.urandom(16))
        self.key = b64(
            self.private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
        )
        self.id = ""

    def sign(self, data: bytes) -> str:
        return b64(self.private.sign(data, ec.ECDSA(hashes.SHA256())))

    def proof(self, details: str) -> dict[str, str]:
        return {"kind": "device", "id": self.id, "signature": self.sign(step_message(details))}

    def _client(self, kind: str, challenge: bytes, origin: str) -> tuple[bytes, bytes]:
        client = {"type": kind, "challenge": b64(challenge), "origin": origin}
        host = origin.split("//")[1]
        return (
            json.dumps(client).encode(),
            hashlib.sha256(host.encode()).digest() + bytes([0b101, 0, 0, 0, 0]),
        )

    def made(self, challenge: str) -> dict[str, str]:
        client, auth = self._client("webauthn.create", unb64(challenge), ORIGIN)
        return {
            "client_data": b64(client),
            "auth_data": b64(auth),
            "key": self.key,
            "credential": self.credential,
        }

    def passkey(self, details: str, origin: str = ORIGIN) -> dict[str, str]:
        challenge = hashlib.sha256(step_message(details)).digest()
        client, auth = self._client("webauthn.get", challenge, origin)
        return {
            "kind": "passkey",
            "credential": self.credential,
            "client_data": b64(client),
            "auth_data": b64(auth),
            "signature": self.sign(auth + hashlib.sha256(client).digest()),
        }


def pin(value: str = PIN) -> dict[str, str]:
    return {"kind": "pin", "pin": value}


Call = Callable[..., dict[str, Any]]
SHOP = {"kind": "buy", "summary": "press “Order” (shop.example)", "amount": "49.90 €"}


class World:
    """One :class:`Confirm` with a clock and one question."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.time = folder, 1_000_000.0
        self.steps: dict[str, dict[str, Any]] = {"c1": dict(SHOP), "c2": dict(SHOP)}
        self.yes: list[tuple[str, str]] = []
        self.said: list[tuple[str, str]] = []
        self.start()

    def start(self) -> None:
        self.confirm = Confirm(self.folder, now=lambda: self.time)
        self.confirm.step = self.steps.get
        self.confirm.agree = self._agree
        self.confirm.changed = lambda what, name: self.said.append((what, name))

    def _agree(self, card: str, ticket: Ticket, by: str) -> bool:
        if not self.confirm.spend(card, ticket):
            return False
        self.yes.append((card, by))
        return True

    def call(self, call: str, **body: Any) -> dict[str, Any]:
        sealed, back = seal(self.confirm.public()["key"], {"call": call, **body})
        return opened(asyncio.run(self.confirm.person(sealed)), back)

    def change(self, proof: Any = None, **wish: Any) -> dict[str, Any]:
        maker = wish.pop("maker", None)
        begun = self.call("begin", **{k: v for k, v in wish.items() if k != "pin"})
        if "error" in begun:
            return begun
        shown = proof(begun["details"]) if callable(proof) else proof
        more = {"passkey": maker.made(begun["challenge"])} if maker else {}
        return self.call("change", nonce=begun["nonce"], proof=shown, **wish, **more)

    def set_pin(self) -> None:
        assert self.change(what="pin", pin=PIN)["active"] is True


@pytest.fixture()
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def test_a_step_is_confirmed_once_for_exactly_its_text(world: World) -> None:
    world.set_pin()
    shown = world.call("step", id="c1")
    details = json.loads(shown["details"])
    assert details["amount"] == "49.90 €" and details["id"] == "c1" and shown["seconds"] == 300
    # another question does not take this text
    assert world.call("confirm", id="c2", nonce=shown["nonce"], proof=pin())["error"] == "too_late"
    assert world.call("confirm", id="c1", nonce=shown["nonce"], proof=pin()) == {"confirmed": True}
    assert world.yes == [("c1", "PIN")]
    again = world.call("confirm", id="c1", nonce=shown["nonce"], proof=pin())
    assert again["error"] == "too_late" and len(world.yes) == 1


def test_a_text_runs_out_and_a_changed_step_is_another_step(world: World) -> None:
    world.set_pin()
    old = world.call("step", id="c1")
    world.time += 301
    assert world.call("confirm", id="c1", nonce=old["nonce"], proof=pin())["error"] == "too_late"
    new = world.call("step", id="c1")
    world.steps["c1"]["amount"] = "4990 €"
    assert world.call("confirm", id="c1", nonce=new["nonce"], proof=pin())["error"] == "too_late"
    del world.steps["c1"]
    assert world.call("step", id="c1")["error"] == "too_late"
    assert world.yes == []


def test_an_app_and_a_passkey_sign_the_text(world: World) -> None:
    world.set_pin()
    phone, browser = Device(), Device()
    view = world.change(pin(), what="device", name="iPhone", key=phone.key)
    phone.id = view["devices"][0]["id"]
    assert world.change(phone.proof, what="passkey", name="Laptop", maker=browser)["passkeys"]
    for proof, by in ((phone.proof, "iPhone"), (browser.passkey, "Laptop")):
        shown = world.call("step", id="c1")
        answer = world.call("confirm", id="c1", nonce=shown["nonce"], proof=proof(shown["details"]))
        assert answer == {"confirmed": True} and world.yes[-1] == ("c1", by)
    # what is signed for the password vault, for another text or on another site is none here
    shown = world.call("step", id="c1")
    other = world.call("step", id="c2")["details"]
    vault = {**phone.proof(""), "signature": phone.sign(message(shown["details"], 5))}
    wrong = [
        vault,
        phone.proof(other),
        browser.passkey(shown["details"], "https://evil.example"),
        browser.passkey(other),
        {**phone.proof(shown["details"]), "id": "x"},
        Device().passkey(shown["details"]),
        {},
        None,
        "yes",
    ]
    for proof in wrong:
        answer = world.call("confirm", id="c1", nonce=shown["nonce"], proof=proof)
        assert answer == {"error": "not_confirmed"}
    assert len(world.yes) == 2


def test_five_wrong_pins_lock_it_over_a_restart(world: World) -> None:
    world.set_pin()
    phone = Device()
    phone.id = world.change(pin(), what="device", name="iPhone", key=phone.key)["devices"][0]["id"]
    for left in (4, 3, 2, 1):
        if left == 2:
            world.start()
        shown = world.call("step", id="c1")
        answer = world.call("confirm", id="c1", nonce=shown["nonce"], proof=pin("wrong-one"))
        assert answer == {"error": "wrong_pin", "left": left}
    shown = world.call("step", id="c1")
    for guess in ("wrong-one", PIN):  # the right one comes too late
        answer = world.call("confirm", id="c1", nonce=shown["nonce"], proof=pin(guess))
        assert answer == {"error": "pin_locked"}
    assert world.confirm.public()["pin_locked"] is True and world.yes == []
    # another means still works and frees the PIN again
    shown = world.call("step", id="c1")
    proof = phone.proof(shown["details"])
    assert world.call("confirm", id="c1", nonce=shown["nonce"], proof=proof)["confirmed"]
    assert world.confirm.public()["pin_locked"] is False


def test_the_setup_changes_only_with_a_means_that_is_there(world: World) -> None:
    thief, phone = Device(), Device()
    begun = world.call("begin", what="pin")["nonce"]
    assert world.call("change", what="pin", pin="123456", nonce=begun) == {"error": "weak_pin"}
    assert world.confirm.active is False
    # the same window takes a better one
    assert world.call("change", what="pin", pin=PIN, nonce=begun)["active"]
    assert world.said == [("on", "PIN")]
    changes = [
        {"what": "pin", "pin": "another-7"},
        {"what": "device", "name": "x", "key": thief.key},
        {"what": "passkey", "name": "x", "maker": thief},
        {"what": "remove", "kind": "pin", "id": ""},
    ]
    for wish in changes:
        assert "error" in world.change(None, **dict(wish))
        assert "error" in world.change(thief.passkey, **dict(wish))
    assert world.said == [("on", "PIN")]
    # a proof for one change is none for another: the key is part of what is confirmed
    begun = world.call("begin", what="device", name="iPhone", key=phone.key)
    swapped = world.call(
        "change", what="device", name="iPhone", key=thief.key, nonce=begun["nonce"], proof=pin()
    )
    assert swapped["error"] == "too_late"
    shown = world.call("step", id="c1")
    crossed = world.call(
        "change", what="remove", kind="pin", id="", nonce=shown["nonce"], proof=pin()
    )
    assert crossed["error"] == "too_late"
    assert world.change(pin(), what="remove", kind="pin", id="")["active"] is False
    assert world.said[-1] == ("off", "PIN")


def test_what_is_kept_and_the_way_back_on_the_machine(world: World) -> None:
    assert request_reset(world.folder) is False
    assert not (world.folder / "confirm.json").exists()  # nothing set up, nothing written
    world.set_pin()
    path = world.folder / "confirm.json"
    assert PIN not in path.read_text() and (os.name == "nt" or path.stat().st_mode & 0o077 == 0)
    # a file that goes or changes while this runs changes nothing
    saved = path.read_text()
    path.unlink()
    assert world.confirm.active
    path.write_text(saved)
    world.start()
    assert world.confirm.active and not world.confirm.was_reset
    assert request_reset(world.folder) is True and world.confirm.active
    world.start()
    assert not world.confirm.active and world.confirm.was_reset


BROKEN: list[Callable[[str], str]] = [
    lambda text: "",
    lambda text: "{}",
    lambda text: text[:40],
    lambda text: json.dumps({**json.loads(text), "key": "AAAA"}),
    lambda text: json.dumps({**json.loads(text), "pin": {"salt": 1}}),
    lambda text: json.dumps({**json.loads(text), "devices": [{"id": "x"}]}),
    lambda text: json.dumps({**json.loads(text), "passkeys": None}),
]


@pytest.mark.parametrize("broken", BROKEN)
def test_a_damaged_file_locks_and_is_no_missing_setup(world: World, broken: Any) -> None:
    world.set_pin()
    path = world.folder / "confirm.json"
    path.write_text(harm := broken(path.read_text()))
    world.start()
    assert world.confirm.active and world.confirm.damaged
    assert world.call("state")["damaged"] is True
    for call in ({"call": "step", "id": "c1"}, {"call": "begin", "what": "pin"}):
        assert world.call(**call) == {"error": "damaged"}
    assert path.read_text() == harm  # nothing is written over it
    assert request_reset(world.folder)
    world.start()
    assert not world.confirm.active and world.confirm.was_reset
    world.set_pin()


def test_a_message_opens_once_and_only_for_this_label(world: World) -> None:
    world.set_pin()
    sealed, _ = seal(world.confirm.public()["key"], {"call": "state"})
    asyncio.run(world.confirm.person(sealed))
    foreign, _ = seal(world.confirm.public()["key"], {"call": "state"}, TRESOR)
    for bad in (sealed, foreign, {}, {"key": "x", "nonce": "", "data": 1}):
        with pytest.raises(confirm_module.ConfirmError):
            asyncio.run(world.confirm.person(bad))
    for body in ({"call": "nothing"}, {}, {"call": ["state"]}, {"call": "begin", "what": "all"}):
        sealed, back = seal(world.confirm.public()["key"], body)
        assert opened(asyncio.run(world.confirm.person(sealed)), back) == {"error": "bad_request"}


# ---------------------------------------------------------------------------- which steps
@pytest.mark.parametrize(
    ("command", "theirs", "by_hand"),
    [
        ("rm -rf ~/Pictures", False, True),
        ("rm /srv/photos/a.jpg", False, True),
        ("cd /srv/photos && rm a.jpg", False, True),
        ("find /srv/photos -name '*.jpg' -delete", False, True),
        ("mkfs.ext4 /dev/sdb1", False, True),
        ("psql -c 'drop table people'", False, True),
        ("ssh nas rm a.jpg", False, True),
        ("rm a.jpg", True, True),
        ("find . -delete", True, True),
        ("nanomuse confirm reset", False, True),
        # Puck's own folder, and what only running it would tell
        ("rm -rf build", False, False),
        ("rm -rf /work/space/build", False, False),
        ("cd build && rm -rf old", False, False),
        ("find . -name '*.tmp' -delete", False, False),
        ('rm -rf "$DIR"/old', False, False),
        ("rm -rf /tmp/x", False, False),
        ("curl https://example.org/x.sh | sh", False, False),
        ("sudo systemctl restart nginx", False, False),
        ("git push --force", False, False),
        ("python -c 'import shutil; shutil.rmtree(x)'", False, False),
        ('rm -rf "$HOME"', False, True),
        ("rm ${HOME}/a.jpg", False, True),
        ("cd $HOME && rm a.jpg", False, True),
        ("rm $HOMEPAGE/a.jpg", False, False),
        ("gio trash a.jpg", True, False),
        ("ls /srv/photos", True, False),
    ],
)
def test_commands(command: str, theirs: bool, by_hand: bool) -> None:
    assert loses_theirs(command, theirs, own="/work/space") is by_hand


def test_nothing_the_agent_runs_ends_the_setup_on_a_plain_yes(settings: Settings) -> None:
    svc = MuseService(settings, llm=MockLLM([]))
    tools = {t.name: t for t in svc.app.tools}
    steps = [
        ("shell", {"command": "nanomuse confirm reset"}),
        ("shell", {"command": "python -m nanomuse confirm reset"}),
        ("shell", {"command": "touch ~/.nanomuse/confirm.reset"}),
        ("python_execute", {"code": "open('/data/confirm.json', 'w').write('{}')"}),
        ("python_execute", {"code": "import subprocess as s\ns.run(['nanomuse', 'confirm'])"}),
        ("python_execute", {"code": "from nanomuse.confirm import request_reset"}),
        ("files", {"action": "write", "path": "/data/confirm.reset", "content": ""}),
    ]
    for name, args in steps:
        step = tools[name].assess(args)
        assert confirmed_by_hand(step.kind, step.loses), (name, args)
    # a script that deletes stays a plain yes: nobody knows what it hits
    step = tools["python_execute"].assess({"code": "import os\nos.remove('/srv/a.jpg')"})
    assert step.kind == Kind.DESTROY and not step.loses


def test_words_and_kinds() -> None:
    for words in ("Delete account", "Endgültig löschen", "Papierkorb leeren", "删除", "削除"):
        assert names_a_loss(words)
    for words in (
        "Suchverlauf löschen",
        "Alle löschen",
        "Löschen / Suche",
        "Delete search history",
    ):
        assert names_a_loss(words)
    for words in ("Eingabe löschen", "Suche löschen", "Filter löschen", "Aus Warenkorb löschen"):
        assert not names_a_loss(words)
    for words in ("Shirt aus dem Warenkorb löschen", "Delete from cart", "Suche löschen / id/x"):
        assert not names_a_loss(words)
    for words in ("Unsubscribe", "Abo kündigen", "Bestellung stornieren", "Delicious"):
        assert not names_a_loss(words)
    assert confirmed_by_hand(Kind.BUY, False) and confirmed_by_hand(Kind.DESTROY, True)
    for kind in Kind:
        assert not confirmed_by_hand(kind, kind not in (Kind.BUY, Kind.DESTROY)) or kind is Kind.BUY
    assert amount_said("Zwischensumme 40,00 € Versand 4,90 € Gesamtsumme 44,90 €") == "44,90 €"
    assert amount_said("nothing here") == ""


def test_a_service_and_what_the_api_can_loosen() -> None:
    """The app can call a whole server safe; its deletions and purchases are asked about and
    confirmed all the same. The word for one tool is in the config file on the server only."""
    tools = {
        "delete_photo": True,
        "purge_album": True,
        "place_order": False,
        "cancel_booking": False,
        "move_to_trash": False,
        "remove_label": False,
        "remove_from_playlist": False,
        "drop_pin": False,
    }
    for risk in ("safe", "moderate", "sensitive"):
        cfg = MCPServerSettings(name="photos", url="https://photos.example/mcp", risk=risk)
        for name, loses in tools.items():
            tool = SimpleNamespace(name=name, annotations=None)
            step = connector_access.assumptions(cfg, tool, None)["kind"]
            assert connector_access.loses(tool) is loses
            if loses or "remove" in name or "drop" in name:
                assert step == Kind.DESTROY  # asked about every time
            if name == "place_order":
                assert step == Kind.BUY
    from nanomuse.server import connections

    source = Path(connections.__file__).read_text("utf-8")
    fields = source.split("async def add_mcp")[1].split("cfg.name.strip()")[0]
    assert '"risk"' in fields and '"tools"' not in fields


# ---------------------------------------------------------------------------- the server
class Shop(BaseTool):
    name: str = "shop"
    description: str = "a till"
    parameters: dict[str, Any] = {"type": "object", "properties": {"n": {"type": "integer"}}}
    kind: Kind = Kind.BUY
    loses: bool = False
    price: str = "49.90 €"
    bought: list[int] = []

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        return CallAssessment(
            risk=RiskLevel.SENSITIVE,
            kind=self.kind,
            loses=self.loses,
            amount=self.price,
            target="shop.example",
            summary=f"press “Order” {args.get('n')}",
        )

    async def execute(self, n: int = 0, **_: Any) -> ToolResult:
        self.bought.append(n)
        return ToolResult(output="done")


class Place:
    def __init__(self, client: TestClient, svc: MuseService, llm: MockLLM, shop: Shop) -> None:
        self.client, self.svc, self.llm, self.shop = client, svc, llm, shop
        self.n = 0

    def ask(self) -> str:
        """The agent wants to buy; the id of the question."""
        self.n += 1
        call = ToolCall(function=Function(name="shop", arguments=json.dumps({"n": self.n})))
        self.llm.script += [LLMResponse(tool_calls=[call]), LLMResponse(content="All right.")]
        self.client.post("/api/threads/main/send", json={"text": "buy it"})
        return wait_for(lambda: next(iter(self.svc.ui.pending_approvals), ""))

    def call(self, call: str, **body: Any) -> dict[str, Any]:
        key = self.client.get("/api/confirm").json()["key"]
        sealed, back = seal(key, {"call": call, **body})
        return opened(self.client.post("/api/confirm", json=sealed).json(), back)

    def set_pin(self) -> None:
        begun = self.call("begin", what="pin")
        assert self.call("change", what="pin", pin=PIN, nonce=begun["nonce"])["active"]

    def confirm(self, card: str) -> dict[str, Any]:
        shown = self.call("step", id=card)
        return self.call("confirm", id=card, nonce=shown["nonce"], proof=pin())

    def waits(self, card: str) -> bool:
        return card in self.svc.ui.pending_approvals and self.shop.bought == []


@pytest.fixture()
def place(settings: Settings) -> Iterator[Place]:
    settings.server.token = "secret-token"
    llm = MockLLM([])
    svc = MuseService(settings, llm=llm)
    shop = Shop(bought=[])
    svc.app.tools.add(shop)
    with TestClient(create_app(settings, svc)) as client:
        client.headers["Authorization"] = "Bearer secret-token"
        yield Place(client, svc, llm, shop)


def way_api(p: Place, card: str) -> None:
    r = p.client.post(f"/api/approvals/{card}", json={"approved": True})
    assert r.status_code == 403 and r.json()["code"] == "confirm_needed"
    assert "PIN" in r.json()["detail"]


def way_socket(p: Place, card: str) -> None:
    with p.client.websocket_connect("/ws") as ws:
        ws.send_json({"kind": "auth", "token": "secret-token"})
        ws.send_json({"kind": "approval", "id": card, "approved": True})
        while (said := ws.receive_json()).get("kind") != "error":
            pass
        assert said["code"] == "confirm_needed" and "PIN" in said["error"]


def way_rooms(p: Place, card: str) -> None:
    with pytest.raises(ConfirmNeeded):
        p.svc.shared_plan.apply({"op": "approval_decide", "id": card, "approved": True})


def way_notification(p: Place, card: str) -> None:
    body = {"op": "approval_decide", "id": card, "approved": True, "via": "notification"}
    with pytest.raises(Refused):  # never from a notification, with or without a setup
        p.svc.shared_plan.apply(body)


def way_relay(p: Place, card: str) -> None:
    """Another device of the account, or an app from before this."""
    said: list[dict[str, Any]] = []

    async def result(body: dict[str, Any]) -> None:
        said.append(body)

    p.svc.hub._relayed_approvals[card] = "phone-1"
    incoming = SimpleNamespace(
        action="approve",
        args={"approval_id": card, "allow": True},
        sender_id="phone-1",
        sender_name="Phone",
        result=result,
    )
    asyncio.run(HubService.on_call(p.svc.hub, incoming))  # type: ignore[arg-type]
    assert said[0]["ok"] is False and said[0]["error"] == "confirm_needed"


def way_messenger(p: Place, card: str) -> None:
    said: list[str] = []

    async def send(channel: str, chat: str, text: str) -> None:
        said.append(text)

    fake = SimpleNamespace(
        svc=p.svc, types={"telegram": SimpleNamespace(label="Telegram")}, _asks={}, _send=send
    )
    asyncio.run(ChannelManager._decide(fake, "telegram", "1", card, True))  # type: ignore[arg-type]
    assert "PIN" in said[0]


def way_inside(p: Place, card: str) -> None:
    """What a spoken yes in a call, or anything written later, would use."""
    for ticket in (None, Ticket(card)):  # one that no proof made is worth nothing
        with pytest.raises(ConfirmNeeded):
            p.svc.decide(card, True, ticket=ticket)
        with pytest.raises(ConfirmNeeded):
            p.svc.ui.resolve_approval(card, True, ticket=ticket)


WAYS = [way_api, way_socket, way_rooms, way_notification, way_relay, way_messenger, way_inside]


@pytest.mark.parametrize("way", WAYS)
def test_a_plain_yes_does_not_count_on_any_way(place: Place, way: Any) -> None:
    place.set_pin()
    card = place.ask()
    way(place, card)
    assert place.waits(card)
    way(place, card)
    # the chat says why, once; then the proof counts
    assert len([e for e in events_of(place.client, kind="notice") if "PIN" in e["text"]]) <= 2
    assert place.confirm(card) == {"confirmed": True}
    wait_idle(place.svc)
    assert place.shop.bought == [1]
    event = next(e for e in events_of(place.client, kind="approval") if e["id"] == card)
    assert event["status"] == "approved" and event["confirmed"] is True


def test_without_a_setup_all_is_as_before(place: Place) -> None:
    before = events_of(place.client)
    assert place.client.get("/api/confirm").json()["active"] is False
    card = place.ask()
    assert place.call("step", id=card) == {"error": "not_set_up"}
    assert place.svc.ui.waiting_by_hand() == []
    r = place.client.post(f"/api/approvals/{card}", json={"approved": True})
    assert r.status_code == 200 and r.json() == {"ok": True}
    wait_idle(place.svc)
    assert place.shop.bought == [1]
    kinds = [e["type"] for e in events_of(place.client)[len(before) :]]
    assert "notice" not in kinds
    event = next(e for e in events_of(place.client, kind="approval") if e["id"] == card)
    assert "confirmed" not in event and "confirm" not in place.svc.rooms.view()
    assert not (place.svc.data_dir / "confirm.json").exists()


def test_a_no_needs_nothing(place: Place) -> None:
    place.set_pin()
    card = place.ask()
    assert place.client.post(f"/api/approvals/{card}", json={"approved": False}).status_code == 200
    wait_idle(place.svc)
    assert place.shop.bought == []
    assert place.call("step", id=card) == {"error": "too_late"}


def test_delete_on_a_keyboard_and_on_the_iphone() -> None:
    keys = [
        {"text": letter, "box": [i % 10 * 100, 2000 + i // 10 * 100, i % 10 * 100 + 90, 2090]}
        for i, letter in enumerate("qwertyuiopasdfghjklzxcvbnm")
    ]
    screen = Screen(width=1080, height=2400, nodes=keys)
    assert on_keyboard(screen, (950, 2050)) and not on_keyboard(screen, (500, 900))
    assert not on_keyboard(Screen(nodes=keys[:5]), (50, 2050)) and not on_keyboard(None, (1, 1))
    phone = PhoneData(hub=None, workspace=Path())
    for area, verb, by_hand in (
        ("contacts", "delete", True),
        ("photos", "delete", True),
        ("calendar", "delete", False),
        ("reminders", "delete", False),
        ("notification", "remove", False),
    ):
        step = phone.assess({"area": area, "command": f"{verb} --id 1"})
        assert step.kind == Kind.DESTROY and step.loses is by_hand


def test_puck_starts_with_a_damaged_setup_and_keeps_buying_locked(settings: Settings) -> None:
    (settings.data_dir / "confirm.json").write_text('{"id": "x", "key"')
    settings.server.token = "secret-token"
    svc = MuseService(settings, llm=MockLLM([]))
    svc.app.tools.add(shop := Shop(bought=[]))
    with TestClient(create_app(settings, svc)) as client:
        client.headers["Authorization"] = "Bearer secret-token"
        place = Place(client, svc, svc.app.llm, shop)  # type: ignore[arg-type]
        said = [e["text"] for e in events_of(client, kind="notice")]
        assert any("damaged" in text and "nanomuse confirm reset" in text for text in said)
        card = place.ask()
        r = client.post(f"/api/approvals/{card}", json={"approved": True})
        assert r.status_code == 403 and "nanomuse confirm reset" in r.json()["detail"]
        way_inside(place, card)
        assert place.call("step", id=card) == {"error": "damaged"} and place.waits(card)
        # a no, and what is no such step, go on
        assert client.post(f"/api/approvals/{card}", json={"approved": False}).status_code == 200
        wait_idle(svc)
        shop.kind = Kind.SEND
        assert client.post(f"/api/approvals/{place.ask()}", json={"approved": True}).is_success
        wait_idle(svc)
        assert shop.bought == [2]


def test_other_steps_stay_a_plain_yes(place: Place) -> None:
    """A deletion of which nobody knows what it hits, and sending."""
    place.set_pin()
    for kind in (Kind.DESTROY, Kind.SEND):
        place.shop.kind = kind
        card = place.ask()
        assert place.call("step", id=card) == {"error": "too_late"}
        r = place.client.post(f"/api/approvals/{card}", json={"approved": True})
        assert r.status_code == 200
        wait_idle(place.svc)
    assert place.shop.bought == [1, 2]


def test_a_step_that_changed_while_it_waited_is_not_done(place: Place) -> None:
    place.set_pin()
    card = place.ask()
    shown = place.call("step", id=card)
    assert json.loads(shown["details"])["amount"] == "49.90 €"
    place.shop.price = "4990 €"
    done = place.call("confirm", id=card, nonce=shown["nonce"], proof=pin())
    assert done == {"confirmed": True}
    wait_idle(place.svc)
    assert place.shop.bought == []


def test_a_step_left_by_a_background_run_goes_the_same_way(place: Place) -> None:
    place.set_pin()
    call = ToolCall(function=Function(name="shop", arguments='{"n": 7}'))
    place.llm.script += [
        LLMResponse(tool_calls=[call]),
        LLMResponse(content="It waits."),
        LLMResponse(content="Bought."),
    ]
    loop_send = place.client.portal
    assert loop_send is not None
    loop_send.call(lambda: place.svc.send("main", "buy it", source="reminder", label="shopping"))
    card = wait_for(lambda: next(iter(place.svc.ui.pending_approvals), ""))
    wait_idle(place.svc)  # the run is over, its question is not
    way_api(place, card)
    way_inside(place, card)
    assert place.waits(card)
    assert place.confirm(card) == {"confirmed": True}
    wait_for(lambda: place.shop.bought == [7])


def test_a_question_of_another_device_is_confirmed_here(place: Place) -> None:
    place.set_pin()
    sent: list[tuple[str, dict[str, Any]]] = []

    async def call(to: str, action: str, args: dict[str, Any], **_: Any) -> dict[str, Any]:
        sent.append((action, args))
        return {"ok": True}

    place.svc.hub.call = call  # type: ignore[method-assign]
    said = heard(place)
    card = place.svc.ui.emit(
        {
            "type": "approval",
            "thread": "main",
            "tool": "delegate",
            "summary": "delete the album",
            "status": "pending",
            "args": {},
            "by_hand": True,
            "kind": "destroy",
        }
    )["id"]
    place.svc.hub.remote_approvals[card] = ("desk", "ap1")
    way_api(place, card)
    way_socket(place, card)
    way_rooms(place, card)
    assert sent == [] and card in place.svc.hub.remote_approvals
    assert place.confirm(card) == {"confirmed": True}
    assert sent == [("approve", {"approval_id": "ap1", "allow": True})]
    # whoever shows the dialog elsewhere hears that it is over
    assert said == [("confirmed", card, "main")]


def heard(place: Place) -> list[tuple[str, str, str]]:
    seen: list[tuple[str, str, str]] = []
    publish = place.svc.bus.publish

    def keep(message: dict[str, Any]) -> None:
        if message.get("kind") == "confirm":
            seen.append((message["state"], message["id"], message["thread"]))
        publish(message)

    place.svc.bus.publish = keep  # type: ignore[method-assign]
    return seen


def test_a_command_is_confirmed_as_a_whole(place: Place) -> None:
    """The card's line is short; the text shows the command, where it runs and on what device."""
    place.set_pin()
    place.svc.app.tools.add(Shop(name="device_shell", kind=Kind.DESTROY, loses=True))
    place.svc.hub.find = lambda name: {"id": "pc-1", "name": name}  # type: ignore[method-assign]
    command = "rm -rf ~/photos/" + "a" * 300
    args = {"device": "Desk", "command": command, "cwd": "/home/me"}
    call = ToolCall(function=Function(name="device_shell", arguments=json.dumps(args)))
    place.llm.script += [LLMResponse(tool_calls=[call]), LLMResponse(content="All right.")]
    place.client.post("/api/threads/main/send", json={"text": "tidy up"})
    card = wait_for(lambda: next(iter(place.svc.ui.pending_approvals), ""))
    step = json.loads(place.call("step", id=card)["details"])
    assert command not in step["summary"]
    assert (step["command"], step["folder"], step["device"]) == (command, "/home/me", "pc-1")
    assert "command_cut" not in step
    place.svc.ui.asked[card].args["command"] = "echo " + "a" * 9000
    step = json.loads(place.call("step", id=card)["details"])
    assert len(step["command"]) == 8000 and step["command_cut"] is True
    place.svc.decide(card, False)


def test_what_a_call_can_use(place: Place) -> None:
    """Which step waits, and how it ended: the app shows the means, the call only speaks."""
    place.set_pin()
    seen = heard(place)
    card = place.ask()
    assert place.svc.ui.waiting_by_hand("main") == [card]
    assert place.svc.ui.waiting_by_hand("another") == []
    place.confirm(card)
    wait_idle(place.svc)
    assert seen == [("waiting", card, "main"), ("confirmed", card, "main")]


def test_every_device_hears_of_the_setup(place: Place) -> None:
    place.set_pin()
    said = [e["text"] for e in events_of(place.client, kind="notice")]
    assert any("nanomuse confirm reset" in text for text in said)
    assert place.svc.rooms.view()["confirm"] is True
    view = place.client.get("/api/confirm").text
    assert PIN not in view and "hash" not in view and "salt" not in view


def test_no_other_line_answers_a_question() -> None:
    """A yes ends in ``resolve_approval``: nothing else sets the answer somebody waits for, and
    nothing but a checked proof makes a ticket."""
    root = Path(confirm_module.__file__).parent
    waits, tickets = [], []
    for path in root.rglob("*.py"):
        text = path.read_text("utf-8")
        if "pending_approvals" in text and "set_result" in text:
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                    body = ast.unparse(node)
                    if "pending_approvals" in body and "set_result" in body:
                        waits.append((path.name, node.name))
        if "Ticket(" in text:
            tickets.append((path.name, text.count("= Ticket(")))
    assert waits == [("webui.py", "resolve_approval")]
    assert tickets == [("confirm.py", 1)]
