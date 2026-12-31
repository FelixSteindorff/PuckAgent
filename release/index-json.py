#!/usr/bin/env python3
"""Writes index.json, which every app asks for the newest version, from the releases on GitHub.

    python release/index-json.py > index.json
    gh release upload v1.1.0 index.json --clobber

The apps read it from the newest release and ask GitHub's API when it is missing there.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

REPO = "FelixSteindorff/PuckAgent"


def index(releases: list[dict[str, Any]]) -> dict[str, Any]:
    out = [
        {
            "tag": r["tag_name"],
            "name": r.get("name") or r["tag_name"],
            "published_at": r["published_at"],
            "assets": [
                {"name": a["name"], "size": a["size"]}
                for a in r.get("assets", [])
                if a["name"] != "index.json"
            ],
        }
        for r in releases
        if not r.get("draft") and not r.get("prerelease")
    ]
    out.sort(key=lambda r: tuple(int(p) for p in r["tag"].lstrip("v").split(".")), reverse=True)
    return {"repo": REPO, "releases": out}


if __name__ == "__main__":
    said = subprocess.run(
        ["gh", "api", f"repos/{REPO}/releases"], capture_output=True, text=True, check=True
    )
    json.dump(index(json.loads(said.stdout)), sys.stdout, indent=2)
    print()
