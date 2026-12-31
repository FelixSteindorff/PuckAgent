"""Who gets the vault open, and who does not."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from conftest import PIN
from cryptography.hazmat.primitives.asymmetric import ec
from fakes import PASSWORD, SECRET, SERVER, Clock, FakeProvider
from person import Person, Signer, seal

from puck_proof import people
from puck_proof.box import BoxError, Envelope, Store, b64, derive_raw, unb64
from puck_tresor.desk import Desk
from puck_tresor.guard import Refused
from puck_tresor.pair import new_code, tidy

VECTOR = (
    "20f2dc5569bfd1286f71da99b8a66eddd22271f627705003023ae3c8a3045fe6"
    "739b1cf9edcb37e8959eead09267f502db809458f2cc3060e76e941f79dca47f"
)
SHOP = "https://shop.com/login?token=abc"
NOBODY = {"error": "code_needed", "paired": False}


def ask(desk: Desk, task: str = "t1", url: str = SHOP, **more: Any) -> dict[str, Any]:
    return desk.request({"task": task, "url": url, "reason": "to order", "words": "hi", **more})


def refused(code: str, call: Callable[..., object], *args: object) -> None:
    with pytest.raises(Refused) as caught:
        call(*args)
    assert caught.value.code == code


def details(person: Person) -> str:
    return str(person.call("state")["request"])


# ---------------------------------------------------------------------------- the whole way
def test_with_a_pin(desk: Desk, person: Person, provider: FakeProvider) -> None:
    waiting = ask(desk, named=True)
    assert waiting["state"] == "waiting" and desk.ready()["waiting"]
    shown = json.loads(details(person))
    assert shown["site"] == "shop.com" and shown["page"] == "https://shop.com/login"
    assert (shown["reason"], shown["words"], shown["named"]) == ("to order", "hi", True)
    assert not provider.is_open
    out = person.answer(minutes=5, kind="pin", pin=PIN)
    assert out["vault"] == {"open": True, "site": "shop.com", "locks_in": 300}
    done = desk.wait({"id": waiting["id"]})
    assert done["state"] == "approved"
    assert desk.guard.login(done["grant"], "shop", SHOP)["password"] == SECRET
    # handed out once
    assert desk.wait({"id": waiting["id"]}) == {"state": "gone"}
    # the same task on the same site goes on without another question, another task does not
    assert ask(desk)["grant"] == done["grant"]
    assert ask(desk, "t2")["state"] == "waiting"


def with_passkey(person: Person, signer: Signer) -> dict[str, Any]:
    made = signer.made(person.change("passkey_new")["challenge"])
    return person.change("passkey", name="Laptop", **made)


def test_with_a_passkey(desk: Desk, person: Person) -> None:
    signer = Signer()
    assert with_passkey(person, signer)["passkeys"][0]["host"] == "puck.example.org"
    ask(desk)
    proof = signer.passkey(people.message(details(person), 30))
    assert person.answer(**proof)["vault"]["open"]


def test_with_a_paired_app(desk: Desk, person: Person) -> None:
    signer = Signer()
    device = person.change("device", name="iPhone", key=signer.key)["devices"][0]["id"]
    # switching the web off needs no code, switching it on does; the app works either way
    person.call("web_off")
    ask(desk)
    message = people.message(details(person), 30)
    assert person.answer(kind="pin", pin=PIN) == {"error": "web_off"}
    out = person.answer(kind="device", id=device, signature=signer.sign(message))
    assert out["vault"]["open"]


# ---------------------------------------------------------------------------- the agent tries
def test_the_agent_sees_nothing_and_opens_nothing(desk: Desk, person: Person) -> None:
    """It can call all Puck can, the page's address included, and even knows the PIN."""
    agent = Person(desk.public()["key"], desk.person)
    waiting = ask(desk)
    for call in ("state", "history", "web_off", "change", "decide"):
        for client in ("", "x" * 43):
            agent.client = client
            given = {"id": waiting["id"], "approve": True, "minutes": 5, "what": "pin"}
            proof = {"kind": "pin", "pin": PIN}
            assert agent.call(call, **given, pin="918273", proof=proof) == NOBODY
    refused("no_code", agent.pair, "0000-0000-0000-0000")
    new_code(desk.store, desk.now())
    for _ in range(20):
        refused("wrong_code", agent.pair, "0000-0000-0000-0000")
    # what Puck gets to see has neither site nor reason in it
    assert desk.ready() == {"missing": "", "waiting": True, "open": False, "confirm": True}
    assert desk.wait({"id": waiting["id"]}) == {"state": "waiting"}


def test_a_message_works_once_and_only_as_it_was(desk: Desk, person: Person) -> None:
    waiting = ask(desk)
    body = {"call": "decide", "client": person.client, "id": waiting["id"], "approve": True}
    body |= {"minutes": 5, "proof": {"kind": "pin", "pin": PIN}}
    message, _ = seal(person.guard, body)
    changed = message["data"][:-4] + ("AAAA" if message["data"][-4:] != "AAAA" else "BBBB")
    refused("unreadable", desk.person, {**message, "data": changed})
    refused("unreadable", desk.person, {**message, "nonce": "AAAA"})
    desk.person(message)
    assert desk.guard.status()["open"]
    desk.guard.lock()
    refused("unreadable", desk.person, message)
    for broken in ({}, {"key": 5}, {**message, "key": "AAAA"}, {**message, "key": "ä"}):
        refused("unreadable", desk.person, broken)


@pytest.mark.parametrize("kind", ["passkey", "device"])
def test_signatures_that_do_not_count(desk: Desk, person: Person, kind: str) -> None:
    signer, other = Signer(), Signer()
    with_passkey(person, signer)
    device = person.change("device", name="iPhone", key=signer.key)["devices"][0]["id"]

    def proof(by: Signer, message: bytes) -> dict[str, Any]:
        if kind == "device":
            return {"kind": "device", "id": device, "signature": by.sign(message)}
        return {**by.passkey(message), "credential": signer.credential}

    ask(desk)
    first = details(person)
    good = proof(signer, people.message(first, 30))
    person.answer(approve=False)
    ask(desk, "t2")
    now = details(person)
    wrong = [
        good,  # for the earlier request
        proof(signer, people.message(now, 5)),  # for another length of time
        proof(signer, people.message(now.replace("shop.com", "bank.com"), 30)),
        proof(other, people.message(now, 30)),
        {**good, "signature": "?"},
        {"kind": kind},
        {},
    ]
    for one in wrong:
        assert person.answer(**one) == {"error": "not_confirmed"}
    assert not desk.guard.status()["open"]
    assert person.answer(**proof(signer, people.message(now, 30)))["vault"]["open"]


def test_a_passkey_of_another_page_or_without_a_person(desk: Desk, person: Person) -> None:
    signer = Signer()
    for origin in ("http://puck.example.org", "https://a.org/x", "file://", "null"):
        challenge = person.change("passkey_new")["challenge"]
        made = signer.made(challenge)
        client = json.dumps({"type": "webauthn.create", "challenge": challenge, "origin": origin})
        assert person.change(
            "passkey", name="x", **{**made, "client_data": b64(client.encode())}
        ) == {"error": "not_confirmed"}
    with_passkey(person, signer)
    ask(desk)
    message = people.message(details(person), 30)
    signer.flags = 0b001  # there, but not recognised
    assert person.answer(**signer.passkey(message)) == {"error": "not_confirmed"}
    signer.flags, signer.origin = 0b101, "https://evil.puck.example.org"
    assert person.answer(**signer.passkey(message)) == {"error": "not_confirmed"}


def test_localhost_may_have_passkeys(person: Person) -> None:
    assert with_passkey(person, Signer("http://localhost:8787"))["passkeys"]


# ---------------------------------------------------------------------------- the PIN
def test_five_wrong_pins(desk: Desk, person: Person, start: Callable[[], Desk]) -> None:
    signer = Signer()
    with_passkey(person, signer)
    ask(desk)
    for left in (4, 3, 2, 1):
        assert person.answer(kind="pin", pin="000001") == {"error": "wrong_pin", "left": left}
    assert person.answer(kind="pin", pin="000001") == {"error": "pin_locked"}
    assert person.answer(kind="pin", pin=PIN) == {"error": "pin_locked"}
    # a restart does not help
    again = start()
    person.send = again.person
    ask(again)
    assert person.call("state")["pin"] == {"locked": True}
    assert person.answer(kind="pin", pin=PIN) == {"error": "pin_locked"}
    # the passkey still works and gives the PIN back
    proof = signer.passkey(people.message(details(person), 30))
    assert person.answer(**proof)["pin"] == {"locked": False}


@pytest.mark.parametrize("pin", ["", "12345", "123456", "987654", "111111", "121212", "abcdef"])
def test_weak_pins(person: Person, pin: str) -> None:
    assert person.change("pin", pin=pin) == {"error": "weak_pin"}


# ---------------------------------------------------------------------------- the code
def test_the_code(desk: Desk, store: Store, clock: Clock, tmp_path) -> None:
    person = Person(desk.public()["key"], desk.person)
    code = new_code(store, clock())
    for file in tmp_path.iterdir():
        assert tidy(code).encode() not in file.read_bytes()
    clock.minutes(10)
    refused("no_code", person.pair, code)
    code = new_code(store, clock())
    assert person.pair(code.lower().replace("-", " "))["may_change"]
    refused("no_code", person.pair, code)
    clock.minutes(15)
    # still on the list, only no longer allowed to change anything
    assert person.change("pin", pin="918273") == {"error": "code_needed", "paired": True}
    assert person.call("state")["may_change"] is False


def test_only_the_guard_can_answer_a_code(desk: Desk, store: Store, clock: Clock) -> None:
    """Puck gives a key of its own out as the guard's: without the code it gets nowhere."""
    code = new_code(store, clock())
    envelope = Envelope(ec.generate_private_key(ec.SECP256R1()))
    message, _ = seal(envelope.public, {"call": "pair"}, code)
    with pytest.raises(BoxError):
        envelope.open(message)
    refused("wrong_code", desk.person, message)


def test_a_new_code_for_the_same_browser(desk: Desk, person: Person, clock: Clock) -> None:
    old = person.client
    assert len(person.pair(new_code(desk.store, clock()))["clients"]) == 1
    assert person.client != old and person.call("state")["may_change"]


def test_the_keys_the_web_app_derives() -> None:
    """The same numbers are in web/src/tresor.test.ts."""
    raw = derive_raw(
        b"\x01" * 32, "0123456789ABCDEF", b"\x04" + b"\x02" * 64, b"\x04" + b"\x03" * 64
    )
    assert raw.hex() == VECTOR


def test_a_device_taken_out(person: Person) -> None:
    """The way a web app from before does it, inside the quarter of an hour after a code."""
    mine = person.call("state")["clients"][0]
    assert mine["name"] == "Firefox" and "hash" not in mine
    person.change("remove", kind="clients", id=mine["id"])
    assert person.call("state") == NOBODY


def with_app(desk: Desk, clock: Clock, name: str = "iPhone") -> tuple[Person, Signer, str]:
    app, signer = Person(desk.public()["key"], desk.person), Signer()
    app.pair(new_code(desk.store, clock()), name)
    return app, signer, app.change("device", name=name, key=signer.key)["devices"][-1]["id"]


def test_a_lost_phone_goes_without_a_code(desk: Desk, person: Person, clock: Clock) -> None:
    app, signer, device = with_app(desk, clock)
    clock.minutes(60)
    seen = person.call("state")
    assert not seen["may_change"] and [c["device"] for c in seen["clients"]] == [None, device]
    assert [c["you"] for c in seen["clients"]] == [True, False]
    ask(desk)
    message = people.message(details(person), 30)
    out = person.call("remove", kind="devices", id=device)
    # both of its entries: it neither approves nor sees anything any more
    assert out["devices"] == [] and [c["name"] for c in out["clients"]] == ["Firefox"]
    assert app.call("state") == NOBODY
    proof = {"kind": "device", "id": device, "signature": signer.sign(message)}
    wanted = json.loads(details(person))["id"]
    decided = {"id": wanted, "approve": True, "minutes": 30, "proof": proof}
    assert app.call("decide", **decided) == NOBODY
    assert person.call("decide", **decided) == {"error": "not_confirmed"}
    line = person.call("history")["history"][1]
    assert (line["what"], line["name"], line["by"]) == ("removed", "iPhone", "Firefox")


def test_the_browser_side_of_an_app_takes_its_key_along(
    desk: Desk, person: Person, clock: Clock
) -> None:
    with_app(desk, clock)
    entry = person.call("state")["clients"][1]["id"]
    assert person.call("remove", kind="clients", id=entry)["devices"] == []


def test_an_app_has_one_key_also_after_a_new_code(desk: Desk, person: Person, clock: Clock) -> None:
    app, signer, device = with_app(desk, clock)
    # paired again: the key it has goes on, and a new one takes its place
    assert app.pair(new_code(desk.store, clock()), "iPhone")["devices"][0]["id"] == device
    assert app.change("device", name="", key=signer.key) == {"error": "bad_request"}
    assert len(app.call("state")["devices"]) == 1
    (new,) = app.change("device", name="iPhone", key=Signer().key)["devices"]
    assert new["id"] != device
    ask(desk)
    signature = signer.sign(people.message(details(person), 30))
    assert app.answer(kind="device", id=device, signature=signature) == {"error": "not_confirmed"}


def test_a_stolen_browser_is_a_nuisance_and_no_more(
    desk: Desk, person: Person, clock: Clock, provider: FakeProvider
) -> None:
    """Everything it can send, without a code and without the PIN or a passkey."""
    signer = Signer()
    with_passkey(person, signer)
    _, _, device = with_app(desk, clock)
    clock.minutes(60)
    before = json.loads(json.dumps(desk.state))
    mine = Signer()
    changes: list[dict[str, Any]] = [
        {"what": "pin", "pin": "918273"},
        {"what": "device", "name": "x", "key": mine.key},
        {"what": "passkey_new"},
        {"what": "passkey", "name": "x", **mine.made("AAAA")},
        {"what": "web", "on": True},
        {"what": "account", "server": SERVER, "email": "me@example.org", "password": "x"},
        {"what": "collection", "id": "private"},
        {"what": "forget"},
        {"what": "remove", "kind": "pin"},
    ]
    for body in changes:
        assert person.call("change", **body) == {"error": "code_needed", "paired": True}
    for kind in ("pin", "account", "history", "web", "denied", None):
        for one in ("pin", device, None, ["x"]):
            assert person.call("remove", kind=kind, id=one) == {"error": "bad_request"}
    assert person.call("remove", kind="devices", id="nobody") == {"error": "bad_request"}
    kept = ("account", "pin", "passkeys", "devices", "web", "id", "key")
    assert {k: desk.state[k] for k in kept} == {k: before[k] for k in kept}

    # it takes everything off the list, itself last, and switches the web off
    ask(desk)
    person.call("web_off")
    for kind in ("passkeys", "devices", "clients"):
        for one in person.call("state")[kind]:
            if not one.get("you"):
                person.call("remove", kind=kind, id=one["id"])
    out = person.call("state")
    assert (out["passkeys"], out["devices"], out["web"]) == ([], [], False)
    assert out["missing"] == "no_way_to_approve"
    for proof in (
        {"kind": "pin", "pin": PIN},
        {"kind": "device", "id": device, "signature": mine.sign(b"x")},
        {},
    ):
        assert person.answer(**proof).get("error") in ("web_off", "not_confirmed")
    assert person.call("change", what="web", on=True) == {"error": "code_needed", "paired": True}
    assert not provider.is_open and desk.state["pin"] == before["pin"]
    # whoever has the server is back with one code
    assert person.pair(new_code(desk.store, clock()))["pin"] == {"locked": False}
    assert person.change("web", on=True)["missing"] == ""


def test_nobody_pushes_lines_out_of_the_history(desk: Desk, person: Person, clock: Clock) -> None:
    _, _, device = with_app(desk, clock)
    person.call("remove", kind="devices", id=device)
    ask(desk)
    for _ in range(300):
        person.answer(kind="device", id=device)
        person.call("web_off")
    history = person.call("history")["history"]
    assert "removed" in [line["what"] for line in history] and len(history) < 20
    assert max(line.get("times", 1) for line in history) == 299


def test_last_used(desk: Desk, person: Person, clock: Clock) -> None:
    app, signer, device = with_app(desk, clock)
    first = person.call("state")
    assert first["devices"][0]["used"] is None and first["clients"][0]["used"] == int(clock())
    clock.minutes(60)
    ask(desk)
    signature = signer.sign(people.message(details(app), 30))
    out = app.answer(kind="device", id=device, signature=signature)
    assert out["devices"][0]["used"] == out["clients"][1]["used"] == int(clock())
    assert out["clients"][0]["used"] < int(clock())


def test_what_an_older_guard_kept(desk: Desk, person: Person, start: Callable[[], Desk]) -> None:
    """Entries without a last use, and an app whose two entries know nothing of each other."""
    person.change("device", name="iPhone", key=Signer().key)
    for one in (*desk.state["clients"], *desk.state["devices"]):
        one.pop("used", None)
        one.pop("client", None)
    desk._save()
    again = start()
    person.send = again.person
    out = person.call("state")
    assert out["devices"][0]["used"] is None and out["clients"][0]["device"] is None
    assert person.call("remove", kind="devices", id=out["devices"][0]["id"])["clients"]


# ---------------------------------------------------------------------------- asking
def test_not_set_up(desk: Desk, store: Store, clock: Clock) -> None:
    refused("not_set_up", ask, desk)
    person = Person(desk.public()["key"], desk.person)
    person.pair(new_code(store, clock()))
    person.change("account", server=SERVER, email="puck@example.org", password=PASSWORD)
    refused("not_set_up", ask, desk)
    person.change("collection", id="puck")
    refused("no_way_to_approve", ask, desk)
    person.change("pin", pin=PIN)
    ask(desk)
    person.call("web_off")
    assert desk.ready()["missing"] == "no_way_to_approve"
    assert person.change("web", on=True)["missing"] == ""


def test_a_no_stays_a_no(desk: Desk, person: Person, start: Callable[[], Desk]) -> None:
    waiting = ask(desk)
    person.answer(approve=False)
    assert desk.wait({"id": waiting["id"]}) == {"state": "denied"}
    refused("denied_before", ask, desk)
    refused("denied_before", ask, start(), "t1", "https://login.shop.com/")
    # another site or another task may ask
    assert ask(desk, "t1", "https://bank.com/")["state"] == "waiting"


def test_no_answer_is_a_no(desk: Desk, person: Person, clock: Clock) -> None:
    waiting = ask(desk)
    late = json.loads(details(person))["id"]
    clock.minutes(10)
    proof = {"kind": "pin", "pin": PIN}
    out = person.call("decide", id=late, approve=True, minutes=5, proof=proof)
    assert out == {"error": "too_late"}
    assert desk.wait({"id": waiting["id"]}) == {"state": "expired"}
    refused("denied_before", ask, desk)


def test_one_at_a_time_and_so_many_a_day(desk: Desk, person: Person, clock: Clock) -> None:
    first = ask(desk)
    assert ask(desk) == first
    refused("busy", ask, desk, "t2")
    desk.cancel({"id": first["id"]})
    for task in ("t2", "t3", "t4"):
        desk.cancel({"id": ask(desk, task)["id"]})
    refused("limit_day", ask, desk, "t5")
    clock.minutes(24 * 60)
    assert ask(desk, "t5")["state"] == "waiting"


def test_after_a_restart(desk: Desk, person: Person, start: Callable[[], Desk]) -> None:
    waiting = ask(desk)
    person.answer(kind="pin", pin=PIN)
    again = start()
    assert again.public() == desk.public()
    assert again.ready() == {"missing": "", "waiting": False, "open": False, "confirm": True}
    assert again.wait({"id": waiting["id"]}) == {"state": "gone"}


@pytest.mark.parametrize(
    "body",
    [
        {"task": "t", "url": "http://shop.com/"},
        {"task": "t", "url": "shop"},
        {"task": "", "url": SHOP},
        {"task": "t", "url": SHOP, "reason": "x" * 501},
        {"task": 5, "url": SHOP},
    ],
)
def test_broken_questions(desk: Desk, person: Person, body: dict[str, Any]) -> None:
    with pytest.raises(Refused):
        desk.request(body)
    assert not desk.ready()["waiting"]


@pytest.mark.parametrize("minutes", [0, 121, True, "5", 1.5, None])
def test_minutes_somebody_chose(desk: Desk, person: Person, minutes: Any) -> None:
    ask(desk)
    out = person.answer(minutes=minutes, kind="pin", pin=PIN)
    assert out == {"error": "bad_request"}


# ---------------------------------------------------------------------------- the account
def test_account(desk: Desk, person: Person, provider: FakeProvider) -> None:
    good = {"server": SERVER, "email": "puck@example.org", "password": PASSWORD}
    out = person.change("account", **good)
    assert [c["name"] for c in out["collections"]] == ["Puck", "Private"]
    assert out["collection"] is None and out["missing"] == "not_set_up" and not provider.is_open
    assert person.change("collection", id="other") == {"error": "bad_request"}
    for wrong, code in (
        ({"server": "http://vault.example.org"}, "bad_server"),
        ({"server": "https://me@vault.example.org"}, "bad_server"),
        ({"server": "https://other.example.org"}, "sign_in_failed"),
        ({"password": "wrong"}, "wrong_password"),
        ({"password": ""}, "bad_request"),
        ({"email": "--help@x"}, "bad_request"),
        ({"client_id": "x"}, "bad_request"),
    ):
        assert person.change("account", **{**good, **wrong}) == {"error": code}


def test_forgetting_the_password(desk: Desk, person: Person, provider: FakeProvider) -> None:
    ask(desk)
    person.answer(kind="pin", pin=PIN)
    out = person.change("forget")
    assert out["account"] is None and out["missing"] == "not_set_up"
    assert provider.account is None and not provider.is_open
    assert PASSWORD not in json.dumps(desk.state)


def test_lock_now(desk: Desk, person: Person, provider: FakeProvider) -> None:
    ask(desk)
    person.answer(kind="pin", pin=PIN)
    assert provider.is_open
    person.call("lock")
    assert not provider.is_open


# ---------------------------------------------------------------------------- what is kept
def test_history_and_files_hold_no_secret(desk: Desk, person: Person, tmp_path) -> None:
    ask(desk)
    person.answer(kind="pin", pin=PIN)
    grant = str(ask(desk)["grant"])
    desk.guard.login(grant, "shop", SHOP)
    history = person.call("history")["history"]
    whats = [line["what"] for line in history]
    assert whats[:3] == ["login", "approved", "asked"]
    assert history[1]["by"] == "PIN" and history[0]["entry"] == "Shop"
    said = json.dumps(history)
    for secret in (SECRET, PASSWORD, PIN, person.client, grant, "token=abc"):
        assert secret not in said
        for file in tmp_path.iterdir():
            assert secret.encode() not in file.read_bytes()
    assert PASSWORD not in json.dumps(person.call("state"))


def test_another_key_file(store: Store, desk: Desk, tmp_path) -> None:
    with pytest.raises(BoxError):
        Store(tmp_path, b"x" * 40).read("state")
    with pytest.raises(ValueError):
        Store(tmp_path, b"")
    assert (tmp_path / "state").stat().st_mode & 0o077 == 0


def test_base64() -> None:
    assert unb64(b64(b"\xff\xfe\x00")) == b"\xff\xfe\x00"
    for wrong in (None, 5, "a+b/", "ä", "a"):
        with pytest.raises(BoxError):
            unb64(wrong)


STEP = '{"for": "step", "summary": "order", "amount": "49.90", "nonce": "n1"}'


def test_a_step_of_puck_is_confirmed_with_what_is_there(
    desk: Desk, person: Person, clock: Clock, store: Store
) -> None:
    app, passkey = Signer(), Signer()
    person.pair(new_code(store, clock()), "Phone")
    one = person.change("device", name="Phone", key=app.key)["devices"][-1]["id"]
    challenge = person.change("passkey_new")["challenge"]
    person.change("passkey", name="Laptop", **passkey.made(challenge))
    data = people.step_message(STEP)
    means = desk.means()
    assert means["pin"] and [p["name"] for p in means["passkeys"]] == ["Laptop"]
    assert [d["id"] for d in means["devices"]] == [one]
    assert PIN not in json.dumps(means) and app.key not in json.dumps(means)
    assert desk.confirm(person.step(STEP, kind="pin", pin=PIN)) == {"by": "PIN"}
    assert desk.confirm(person.step(STEP, **passkey.passkey(data))) == {"by": "Laptop"}
    signed = {"kind": "device", "id": one, "signature": app.sign(data)}
    assert desk.confirm(person.step(STEP, **signed)) == {"by": "Phone"}
    # it opens nothing, and the history says who it was and not what
    assert not desk.guard.status()["open"]
    assert desk.state["history"][-1]["what"] == "confirmed"


def test_what_confirms_no_step(desk: Desk, person: Person) -> None:
    good = person.step(STEP, kind="pin", pin=PIN)
    # sealed for one text, handed in with another: the PIN is not even looked at
    refused("not_confirmed", desk.confirm, {**good, "details": STEP.replace("49", "4999")})
    refused("unreadable", desk.confirm, good)  # used up
    refused("unreadable", desk.confirm, person.step(STEP, label=b"puck-tresor-1", kind="pin"))
    stranger = Person(desk.public()["key"], desk.person)
    refused("code_needed", desk.confirm, stranger.step(STEP, kind="pin", pin="guess-1"))
    assert desk.keys.tries_left() == people.PIN_TRIES
    # a yes for the vault is none for a step
    app = Signer()
    old = {"kind": "device", "id": "x", "signature": app.sign(people.message(STEP, 30))}
    assert desk.confirm(person.step(STEP, **old))["error"] == "not_confirmed"
    wrong = desk.confirm(person.step(STEP, kind="pin", pin="wrong-1"))
    assert wrong == {"error": "wrong_pin", "left": people.PIN_TRIES - 1}
    person.call("web_off")
    assert desk.confirm(person.step(STEP, kind="pin", pin=PIN))["error"] == "web_off"
    assert desk.ready()["confirm"] is False and desk.means()["pin"] is False
