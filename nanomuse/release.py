"""Which Puck this is: ``version.json``, the one source of version and build (scripts/version.py)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_SOURCE: dict[str, Any] = json.loads(
    (Path(__file__).parent / "version.json").read_text(encoding="utf-8")
)
VERSION: str = _SOURCE["version"]
BUILD: int = _SOURCE["build"]
# what this Puck rests on, name and version
BASE: str = _SOURCE["base"]
# the newest build made for each kind of device; one that was left out keeps its number
BUILDS: dict[str, int] = _SOURCE["builds"]
# how the device tells the hub: after a plus, so that whoever compares versions ignores the build
ID = f"{VERSION}+{BUILD}"


def view() -> dict[str, Any]:
    """For the web app, and for the account's other devices when they ask ``info``."""
    return {"version": VERSION, "build": BUILD, "base": BASE, "builds": dict(BUILDS)}
