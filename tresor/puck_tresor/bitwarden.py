"""Bitwarden's own command line program behind the guard.

``bw serve`` has no sign-in of its own, so it listens on the container's loopback address and
runs only while the vault is open. Locking kills it, and the key to the vault goes with it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from puck_tresor.provider import Account, Code, Entry, Provider, ProviderError
from puck_tresor.sites import SavedUri

LOGIN = 1
_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# a code with less time left than this would run out before it is typed
_CODE_MIN_SECONDS = 5


class BitwardenCli(Provider):
    def __init__(
        self,
        data: Path,
        bw: str = "bw",
        ca_file: str = "",
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.bw = bw
        self.data = data
        self.clock, self.sleep = clock, sleep
        self._env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(data),
            "BITWARDENCLI_APPDATA_DIR": str(data),
            "BW_NOINTERACTION": "true",
        }
        if ca_file:
            self._env["NODE_EXTRA_CA_CERTS"] = ca_file
        self._process: subprocess.Popen[bytes] | None = None
        self._process_lock = threading.Lock()
        self._url = ""
        # no proxy: the password goes to this very container only
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    # ------------------------------------------------------------------ its file
    def _keep(self) -> None:
        """Locking may hit the program while it writes its file, so there is a copy of the last
        whole one."""
        copy = self.data / "data.json.good.new"
        try:
            whole = (self.data / "data.json").read_bytes()
            json.loads(whole)
            copy.touch(mode=0o600)
            copy.write_bytes(whole)
            copy.replace(self.data / "data.json.good")
        except (OSError, ValueError):
            pass

    def _mend(self) -> None:
        """Only while the program does not run."""
        shutil.rmtree(self.data / "data.json.lock", ignore_errors=True)
        try:
            json.loads((self.data / "data.json").read_bytes())
        except (OSError, ValueError):
            try:
                (self.data / "data.json.good").replace(self.data / "data.json")
            except OSError:
                pass

    # ------------------------------------------------------------------ the program
    def _run(self, *args: str, stdin: str = "", **env: str) -> str:
        try:
            done = subprocess.run(
                [self.bw, *args],
                input=stdin,
                env={**self._env, **env},
                capture_output=True,
                text=True,
                timeout=90,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise ProviderError from None
        if done.returncode:
            raise ProviderError
        return done.stdout

    def _status(self) -> dict[str, Any]:
        try:
            status = json.loads(self._run("status"))
        except ValueError:
            raise ProviderError from None
        return status if isinstance(status, dict) else {}

    def _signed_in(self) -> bool:
        return self._status().get("status") in ("locked", "unlocked")

    def sign_in(self, account: Account) -> None:
        """The program keeps the vault as the server sends it, encrypted."""
        if urlsplit(account.server).scheme != "https":
            raise ProviderError
        self.sign_out()
        self._run("config", "server", account.server.rstrip("/"))
        if account.client_id:
            self._run(
                "login",
                "--apikey",
                BW_CLIENTID=account.client_id,
                BW_CLIENTSECRET=account.client_secret,
            )
        else:
            code = ["--method", "0", "--code", account.code] if account.code else []
            # its answer, the key of a session nobody uses, is dropped
            self._run(
                *("login", account.email, "--raw", "--passwordfile", "/dev/stdin", *code),
                stdin=account.password + "\n",
            )
        self._keep()

    def sign_out(self) -> None:
        """All it knows about the account is in these files."""
        self.lock()
        shutil.rmtree(self.data / "data.json.lock", ignore_errors=True)
        for name in ("data.json", "data.json.good", "data.json.good.new"):
            (self.data / name).unlink(missing_ok=True)

    def collections(self) -> list[tuple[str, str]]:
        return [(str(c.get("id")), str(c.get("name"))) for c in self._list("collections")]

    def _start(self) -> None:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        with self._process_lock:
            self._url = f"http://127.0.0.1:{port}"
            try:
                process = self._process = subprocess.Popen(
                    [self.bw, "serve", "--hostname", "127.0.0.1", "--port", str(port)],
                    env=self._env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                raise ProviderError from None
        deadline = time.monotonic() + 30
        while process.poll() is None and time.monotonic() < deadline:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                return
            except OSError:
                time.sleep(0.05)
        raise ProviderError

    def _call(self, method: str, path: str, body: dict[str, str] | None = None) -> Any:
        if self._process is None:
            raise ProviderError
        request = urllib.request.Request(
            self._url + path,
            json.dumps(body).encode() if body is not None else None,
            {"Content-Type": "application/json"},
            method=method,
        )
        try:
            with self._open(request, timeout=60) as answer:
                out = json.loads(answer.read())
        except urllib.error.HTTPError as exc:
            exc.close()
            raise ProviderError from None
        except (OSError, ValueError):
            raise ProviderError from None
        if not isinstance(out, dict) or not out.get("success"):
            raise ProviderError
        return out.get("data")

    # ------------------------------------------------------------------ Provider
    def unlock(self, password: str) -> None:
        self.lock()
        self._mend()
        if not self._signed_in():
            raise ProviderError
        self._start()
        self._call("POST", "/unlock", {"password": password})

    def lock(self) -> None:
        with self._process_lock:
            process, self._process = self._process, None
        if process is not None:
            process.kill()
            process.wait()

    def sync(self) -> None:
        self._call("POST", "/sync")
        self._keep()

    def _list(self, what: str) -> list[dict[str, Any]]:
        found = (self._call("GET", f"/list/object/{what}") or {}).get("data")
        return [one for one in found or [] if isinstance(one, dict)]

    def collection(self, wanted: str) -> str:
        ids = [one for one, name in self.collections() if wanted in (one, name)]
        if len(ids) != 1:
            raise ProviderError
        return ids[0]

    def entries(self) -> list[Entry]:
        return [_entry(item, False) for item in self._list("items") if item.get("type") == LOGIN]

    def _item(self, entry_id: str) -> dict[str, Any] | None:
        if not _ID.fullmatch(entry_id):
            return None
        # asked for by its id in the whole list: a single call for an unknown id fails the same
        # way as a broken one
        return next(
            (i for i in self._list("items") if i.get("id") == entry_id and i.get("type") == LOGIN),
            None,
        )

    def entry(self, entry_id: str) -> Entry | None:
        item = self._item(entry_id)
        return _entry(item, True) if item else None

    def code(self, entry_id: str) -> Code:
        item = self._item(entry_id)
        if not item:
            raise ProviderError
        period = _period(str((item.get("login") or {}).get("totp") or ""))
        left = period - self.clock() % period
        if left < _CODE_MIN_SECONDS:
            self.sleep(left + 0.2)
            left = period
        value = str((self._call("GET", f"/object/totp/{entry_id}") or {}).get("data") or "")
        if not value:
            raise ProviderError
        return Code(value, int(left))


def _period(secret: str) -> int:
    try:
        period = int(parse_qs(urlsplit(secret).query).get("period", ["30"])[0])
    except ValueError:
        return 30
    return period if 10 <= period <= 300 else 30


def _entry(item: dict[str, Any], with_password: bool) -> Entry:
    login = item.get("login") or {}
    return Entry(
        id=str(item.get("id") or ""),
        name=str(item.get("name") or ""),
        username=str(login.get("username") or ""),
        uris=tuple(
            SavedUri(str(u.get("uri") or ""), u.get("match")) for u in login.get("uris") or []
        ),
        collections=frozenset(item.get("collectionIds") or []),
        usable=not item.get("deletedDate")
        and not item.get("archivedDate")
        and not item.get("reprompt")
        and item.get("viewPassword") is not False,
        has_code=bool(login.get("totp")),
        password=str(login.get("password") or "") if with_password else "",
    )
