"""Runs inside a server image (release/images.sh): `list` names every package with its version and
licence, `check` says what may not be there and what is missing. Prints nothing when all is well."""

from __future__ import annotations

import importlib.metadata
import os
import re
import subprocess
import sys
from pathlib import Path

DOC = Path("/usr/share/doc")
OURS = ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "SOURCES.md", "packages.txt")
# Google's browser with its copy protection, and Bitwarden's program
NOT_OURS = re.compile(r"(?i)^(chrome|chrome-headless-shell|.*widevine.*|bw)$")
ELSEWHERE = ("/usr/share/doc/", "/usr/share/X11/", "/etc/")  # a keyboard layout is called bw
# what install.sh and a person write beside the source
PRIVATE = re.compile(
    r"(?i)^(\.env(\..+)?|(app|relay)\.env|config\.local\.toml|.*\.p8|\.git|id_[a-z0-9]+)$"
)
SKIP = {"/proc", "/sys", "/dev", "/run"}


def debian() -> list[tuple[str, str, str]]:
    said = subprocess.run(
        ["dpkg-query", "-W", "-f", "${Package}\t${source:Package}\t${source:Version}\n"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [(p, s, v) for p, s, v in (line.split("\t") for line in said.splitlines())]


def licence(dist: importlib.metadata.Distribution) -> str:
    meta = dist.metadata
    named = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if "License" in c]
    text = meta.get("License-Expression") or ", ".join(named) or meta.get("License") or ""
    return text.strip().splitlines()[0][:80] if text.strip() else ""


def python() -> list[tuple[str, str, str]]:
    found = importlib.metadata.distributions()
    rows = {(d.metadata["Name"], d.version, licence(d)) for d in found}
    return sorted(rows, key=lambda row: row[0].lower())


def listing() -> str:
    out = ["Debian packages: package, source package, version of the source"]
    out += ["\t".join(row) for row in debian()]
    out += ["", "Python packages: name, version, licence"]
    out += ["\t".join(row) for row in python()]
    return "\n".join(out)


def problems() -> list[str]:
    out = [f"{DOC}/puck/{n} is missing" for n in OURS if not (DOC / "puck" / n).is_file()]
    out += [f"no licence text for {p}" for p, _, _ in debian() if not (DOC / p).exists()]
    out += [f"no licence named by {name}" for name, _, text in python() if not text]
    if Path("/usr/local/bin/node").exists() and not (DOC / "nodejs/copyright").is_file():
        out.append("Node.js without its licence")
    for folder, folders, files in os.walk("/"):
        folders[:] = [f for f in folders if os.path.join(folder, f) not in SKIP]
        for name in (*folders, *files):
            path = os.path.join(folder, name)
            if NOT_OURS.match(name) and not path.startswith(ELSEWHERE):
                out.append(f"may not be passed on: {path}")
            if PRIVATE.match(name):
                out.append(f"looks private: {path}")
    browsers = Path("/ms-playwright")
    if browsers.exists() and any(browsers.iterdir()):
        out.append("a browser is in /ms-playwright")
    return out


if __name__ == "__main__":
    if sys.argv[1] == "list":
        print(listing())
    else:
        found = problems()
        for problem in found:
            print(problem)
        sys.exit(bool(found))
