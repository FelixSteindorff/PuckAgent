"""The parts of the Bitwarden provider that need no Bitwarden; the rest is tests/live."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from puck_tresor.bitwarden import BitwardenCli, _entry, _period
from puck_tresor.provider import Account, ProviderError

ID = "6f3d415e-0402-4ed1-ab62-9f0a84c50658"


def item(**more: Any) -> dict[str, Any]:
    login = {
        "username": "me",
        "password": "pw",
        "totp": "SECRET",
        "uris": [{"uri": "https://a.com"}],
    }
    return {"id": ID, "type": 1, "name": "A", "collectionIds": ["c"], "login": login, **more}


def test_an_entry() -> None:
    entry = _entry(item(), False)
    assert entry.usable and entry.has_code and entry.password == "" and entry.collections == {"c"}
    assert _entry(item(), True).password == "pw"
    assert "SECRET" not in repr(_entry(item(), True))


@pytest.mark.parametrize(
    "kept", [{"deletedDate": "x"}, {"archivedDate": "x"}, {"reprompt": 1}, {"viewPassword": False}]
)
def test_kept_back(kept: dict[str, Any]) -> None:
    assert not _entry(item(**kept), True).usable


def test_a_code_with_time_left(tmp_path: Path, monkeypatch) -> None:
    now = [58.0]
    cli = BitwardenCli(
        tmp_path,
        clock=lambda: now[0],
        sleep=lambda s: now.__setitem__(0, now[0] + s),
    )
    monkeypatch.setattr(cli, "_list", lambda what: [item()])
    monkeypatch.setattr(cli, "_call", lambda *a: {"data": f"code at {now[0]:.0f}"})
    assert cli.code(ID).value == "code at 60"
    assert cli.code(ID).seconds == 29
    with pytest.raises(ProviderError):
        cli.code("../status")


def test_periods() -> None:
    assert _period("JBSWY3DP") == 30
    assert _period("otpauth://totp/x?secret=A&period=60") == 60
    assert _period("otpauth://totp/x?secret=A&period=0") == 30
    assert _period("otpauth://totp/x?secret=A&period=x") == 30


def test_only_https(tmp_path: Path) -> None:
    for server in ("", "http://vault.example.org", "vault.example.org"):
        with pytest.raises(ProviderError):
            BitwardenCli(tmp_path, bw="true").sign_in(Account(server, "a@example.org", "pw"))


@pytest.mark.parametrize("api_key", [False, True])
def test_signing_in_shows_the_password_to_nobody(tmp_path: Path, api_key: bool) -> None:
    """Arguments and environment of a program can be read by others."""
    log, bw = tmp_path / "log", tmp_path / "bw"
    bw.write_text(f'#!/bin/sh\necho "$@" >> {log}\nenv >> {log}\n')
    bw.chmod(0o700)
    more = {"client_id": "user.1", "client_secret": "the key"} if api_key else {"code": "123456"}
    cli = BitwardenCli(tmp_path, bw=str(bw))
    cli.sign_in(Account("https://v.example.org/", "a@example.org", "the password", **more))
    said = log.read_text()
    assert "config server https://v.example.org\n" in said and "the password" not in said
    if api_key:
        assert "login --apikey\n" in said and "BW_CLIENTSECRET=the key" in said
    else:
        assert "--passwordfile /dev/stdin --method 0 --code 123456\n" in said


def test_signing_out_leaves_nothing(tmp_path: Path) -> None:
    for name in ("data.json", "data.json.good", "data.json.good.new"):
        (tmp_path / name).touch()
    (tmp_path / "data.json.lock").mkdir()
    BitwardenCli(tmp_path).sign_out()
    assert not list(tmp_path.iterdir())


def test_a_half_written_file_is_replaced(tmp_path: Path) -> None:
    cli = BitwardenCli(tmp_path)
    file = tmp_path / "data.json"
    file.write_text(json.dumps({"a": 1}))
    cli._keep()
    assert (tmp_path / "data.json.good").stat().st_mode & 0o077 == 0
    file.write_text('{"a": ')
    cli._keep()
    (tmp_path / "data.json.lock").mkdir()
    cli._mend()
    assert json.loads(file.read_text()) == {"a": 1}
    assert not (tmp_path / "data.json.lock").exists()


def test_without_the_program(tmp_path: Path) -> None:
    cli = BitwardenCli(tmp_path, bw=str(tmp_path / "none"))
    with pytest.raises(ProviderError):
        cli.unlock("pw")
    with pytest.raises(ProviderError):
        cli.sync()
