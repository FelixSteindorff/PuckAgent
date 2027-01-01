#!/usr/bin/env python3
"""What Puck has taken out, and whether a merge from nanoMuse or OpenMinis brought it back.

    python scripts/gone.py                   # report; exits 1 when something is back
    python scripts/gone.py --remove          # take it out again, with `git rm`
    python scripts/gone.py --add <commit>    # put on the list what was deleted since <commit>

Git deletes nothing twice: a file upstream adds to a folder we removed arrives without a word, and
one they changed arrives as a conflict. The list is ``scripts/gone.txt``, one file or folder a line;
a folder ends with a slash, ``*`` stands for anything within a name. Nothing is deleted without
``--remove``: what came back may be wanted now, and then its line goes from the list instead.
"""

from __future__ import annotations

import argparse
import fnmatch
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
LIST = ROOT / "scripts" / "gone.txt"
#: Built files: their names change with every build.
BUILT = ("nanomuse/server/static/", "cloud/nanomuse_cloud/console/admin/")


def git(*args: str) -> list[str]:
    done = subprocess.run(
        ["git", "-c", "core.quotePath=false", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.splitlines()


def entries(text: str) -> list[str]:
    return [line for line in text.splitlines() if line and not line.startswith("#")]


def back(listed: Iterable[str], there: Iterable[str]) -> list[str]:
    """Those of the files ``there`` that are on the list."""
    listed = list(listed)
    folders = tuple(x for x in listed if x.endswith("/"))
    names = {x for x in listed if "*" not in x}
    patterns = [x for x in listed if "*" in x]
    return [
        f
        for f in there
        if f in names or f.startswith(folders) or any(fnmatch.fnmatchcase(f, p) for p in patterns)
    ]


def shortest(deleted: Iterable[str], there: Iterable[str]) -> list[str]:
    """The same files with a folder for all of them where nothing of it is left."""
    full = {str(p) for f in there for p in PurePosixPath(f).parents}
    out = set()
    for name in deleted:
        gone = [str(p) for p in PurePosixPath(name).parents if str(p) not in full]
        out.add(gone[-1] + "/" if gone else name)
    return sorted(out)


def add(since: str) -> None:
    there = git("ls-files")
    old = git("diff", "--no-renames", "--diff-filter=D", "--name-only", since)
    new = shortest((f for f in old if not f.startswith(BUILT)), there)
    text = LIST.read_text("utf-8")
    head = [line for line in text.splitlines() if line.startswith("#")]
    LIST.write_text("\n".join([*head, *sorted({*entries(text), *new})]) + "\n", "utf-8")


def main() -> int:
    usage = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0], allow_abbrev=False)
    usage.add_argument("--remove", action="store_true", help="take out again what came back")
    usage.add_argument("--add", metavar="COMMIT", help="list what was deleted since this commit")
    given = usage.parse_args()
    if given.add:
        add(given.add)
    found = back(entries(LIST.read_text("utf-8")), dict.fromkeys(git("ls-files")))
    if given.remove and found:
        git("rm", "-q", "--ignore-unmatch", "-f", "--", *found)
        print(f"removed: {len(found)} files")
        return 0
    for name in found:
        print(name)
    print(f"{len(found)} files are back" if found else "nothing came back")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
