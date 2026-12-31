#!/usr/bin/env python3
"""Build the helper the thin desktop app carries (nanomuse/helper, docs/desktop-thin.md) at
harness/desktop/helper/, where electron-builder.thin.yml picks it up, and start it once.

    python scripts/desktop-app/build-helper.py        # from a venv with the package and pyinstaller
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "build" / "helper"
TARGET = ROOT / "harness" / "desktop" / "helper"
NAME = "puck-helper.exe" if sys.platform == "win32" else "puck-helper"


def build() -> Path:
    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
            "--distpath", str(WORK / "dist"), "--workpath", str(WORK / "work"),
            str(ROOT / "scripts" / "desktop-app" / "puck_helper.spec"),
        ],
        check=True,
        cwd=ROOT,
    )  # fmt: skip
    shutil.rmtree(TARGET, ignore_errors=True)
    shutil.copytree(WORK / "dist" / "puck-helper", TARGET, symlinks=True)
    return TARGET / NAME


def check(exe: Path) -> None:
    """It starts, says its level, tries the hub, and ends with its input."""
    with tempfile.TemporaryDirectory() as folder:
        start = {
            "type": "start", "hub": "ws://127.0.0.1:9/v1/hub", "key": "none", "server": "none",
            "device": "none", "name": "check", "folder": folder,
        }  # fmt: skip
        done = subprocess.run(
            [str(exe)], input=json.dumps(start).encode() + b"\n", capture_output=True, timeout=60
        )
    first = json.loads(done.stdout.splitlines()[0])
    if done.returncode != 0 or first != {
        "type": "level",
        "level": "cautious",
        "wanted": "cautious",
    }:
        raise SystemExit(f"the helper does not start: {done.stdout!r} {done.stderr!r}")


def look_inside() -> None:
    """No agent and no model code came along."""
    packed = (WORK / "work" / "puck_helper" / "PYZ-00.toc").read_text(encoding="utf-8")
    found = [
        name
        for name in ("nanomuse.agent", "nanomuse.llm", "nanomuse.server", "openai", "httpx", "mcp")
        if f"('{name}'" in packed
    ]
    if found or "('nanomuse.helper.core'" not in packed:
        raise SystemExit(f"the helper carries what it should not: {found}")


if __name__ == "__main__":
    helper = build()
    look_inside()
    check(helper)
    size = sum(p.stat().st_size for p in TARGET.rglob("*") if p.is_file()) / 1e6
    print(f"helper: {helper} ({size:.0f} MB)")
