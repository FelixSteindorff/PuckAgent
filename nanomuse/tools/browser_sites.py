"""The sites a browser profile is signed in to, and signing out of them.

A browser does not know what "signed in" means; it keeps cookies. So the list has two parts:
the sites where a password or a code was entered in this browser, which is what a person means,
and the other sites that keep something here. The first part is remembered next to the cookies,
in the profile's own folder, as names and dates.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

FILE = "puck-sites.json"
_HOST = re.compile(r"[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?")
# second-level names under which countries sell addresses: bbc.co.uk is a site, co.uk is not
_SHARED = frozenset("ac co com edu gob gouv gov go mil ne net nom or org".split())


def site_of(host: str) -> str:
    """The site a host belongs to: ``mail.example.org`` is ``example.org``."""
    host = host.strip(".").lower()
    parts = host.split(".")
    if len(parts) <= 2 or parts[-1].isdigit():
        return host
    keep = 3 if len(parts[-1]) == 2 and parts[-2] in _SHARED else 2
    return ".".join(parts[-keep:])


def valid_site(site: str) -> bool:
    return _HOST.fullmatch(site) is not None and ".." not in site


class SignedIn:
    """Where a password or a code was entered in this profile."""

    def __init__(self, profile_dir: Path) -> None:
        self.path = profile_dir / FILE

    def all(self) -> dict[str, str]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}

    def _save(self, sites: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        draft = self.path.with_suffix(".tmp")
        draft.write_text(json.dumps(sites, indent=1), encoding="utf-8")
        draft.replace(self.path)

    def add(self, host: str) -> None:
        site = site_of(host)
        if valid_site(site):
            self._save({**self.all(), site: datetime.now(UTC).isoformat(timespec="seconds")})

    def remove(self, site: str) -> None:
        sites = self.all()
        if sites.pop(site, None) is not None:
            self._save(sites)


def overview(hosts: Iterable[str], signed_in: dict[str, str]) -> list[dict[str, Any]]:
    """Every site that keeps something, those with a sign-in first. A site that keeps nothing
    any more is not signed in either."""
    sites = {site_of(h) for h in hosts if h}
    rows = [{"site": s, "signed_in": s in signed_in, "since": signed_in.get(s, "")} for s in sites]
    return sorted(rows, key=lambda r: (not r["signed_in"], r["site"]))


__all__ = ["SignedIn", "overview", "site_of", "valid_site"]
