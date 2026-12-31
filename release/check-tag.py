#!/usr/bin/env python3
"""Whether this commit may carry a release tag: `python release/check-tag.py v1.1.0`.

The tag is the version of the tree, the commit is on GitHub's main, the changelog has a date for it
and the text for the release is written.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def problems(tag: str, root: Path = ROOT) -> list[str]:
    version = json.loads((root / "nanomuse" / "version.json").read_text("utf-8"))["version"]
    if tag != f"v{version}":
        return [f"the tag is {tag}, the tree is version {version}"]
    out = []
    changelog = (root / "CHANGELOG.md").read_text("utf-8")
    if not re.search(rf"^## \[{re.escape(version)}\] - \d{{4}}-\d\d-\d\d$", changelog, re.M):
        out.append(f"CHANGELOG.md has no date for {version}")
    notes = root / "release" / "notes" / f"{version}.md"
    if not notes.is_file() or not notes.read_text("utf-8").strip():
        out.append(f"the text of the release is missing: release/notes/{version}.md")
    return out


if __name__ == "__main__":
    found = problems(sys.argv[1])
    on_main = subprocess.run(
        ["git", "merge-base", "--is-ancestor", "HEAD", "origin/main"], cwd=ROOT, check=False
    )
    if on_main.returncode:
        found.append("this commit is not on main")
    for problem in found:
        print(problem, file=sys.stderr)
    sys.exit(bool(found))
