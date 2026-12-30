#!/usr/bin/env python3
"""Puck's name on nanoMuse's tree. Idempotent: run it again after every merge from upstream.

    python scripts/puck_brand.py            # apply
    python scripts/puck_brand.py --check    # report only; exits 1 when something is left

It changes the words people read, never what programs compare: identifiers, notification names,
User-Agent values, file paths, the relay protocol and the Python package keep upstream's names, so
that merges stay small and older clients keep working. Notices of authorship stay as they are.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "Puck"
SERVER = "Puck Server"  # upstream: nanoMuse Cloud, the relay; here it is always somebody's own
REPO = "FelixSteindorff/PuckAgent"

TREES = [
    "android/src/android/app/src",
    "android/src/ios",
    "cloud/console/index.html",
    "cloud/console/src",
    "cloud/nanomuse_cloud",
    "harness/desktop/resources",
    "harness/desktop/src",
    "harness/dsh-nanomuse/assets",
    "harness/dsh-nanomuse/src",
    "nanomuse",
    "cloud/tests",
    "harness/desktop/tests",
    "harness/dsh-nanomuse/tests",
    "tests",
    "config",
    "web/index.html",
    "web/public",
    "web/src",
]
KINDS = {
    ".kt",
    ".xml",
    ".swift",
    ".xcstrings",
    ".strings",
    ".plist",
    ".py",
    ".ts",
    ".tsx",
    ".json",
    ".html",
    ".webmanifest",
    ".md",
    ".txt",
    ".js",
    ".css",
    ".mjs",
    ".toml",
}
SKIP = (
    "nanomuse/server/static/",
    "cloud/nanomuse_cloud/console/",
    "android/src/ios/iSH/",
    "android/src/ios/Vendor/",
    # what these read is a client's User-Agent, not a name on a page
    "cloud/nanomuse_cloud/analytics.py",
    "cloud/nanomuse_cloud/anti_abuse.py",
    "cloud/nanomuse_cloud/client.py",
    "cloud/tests/test_analytics.py",
    "cloud/tests/test_anti_abuse.py",
    "cloud/tests/test_client.py",
    "cloud/tests/test_github.py",
    # about upstream's own pages and its script for the OpenMinis tree
    "tests/test_puck_brand.py",
    "tests/test_rebrand.py",
    "tests/test_readme_contributors.py",
)

# Not part of a longer name, a path, a User-Agent ("nanoMuse-iOS/1") or a dotted key ("nanoMuse.openChat").
WORD = r"(?:(?<![A-Za-z0-9_/.@-])|(?<=AI-)|(?<=Puck-))nanoMuse(?![A-Za-rt-z0-9_/]|s[a-z]|-(?:\d|iOS|Android|Desktop|Web|Pool|unattended)|\.[a-z]| Computer Use| Computer(?=\"))"
#: Folders on people's disks keep their name: join(home, 'nanoMuse'), home / "Documents" / "nanoMuse".
FOLDER_LINE = re.compile(r"join\(|home\(?\)? /|/ [\"']Documents[\"']")
KEEP = "\ue0ff"  # stands in for a kept name while the rules run; sources do contain real NULs
FOLDER = re.compile(r"([\"'])nanoMuse\1")
GITHUB = f"https://github.com/{REPO}"
#: No server is anybody's default: a reserved name nothing answers at (RFC 6761). The apps ask for one's own.
NO_SERVER = "puck-server.invalid"
SITE = r"https://(?:www\.)?nanomuse\.cn"
RULES = [
    # Updates and downloads come from this repository's releases, never from upstream's.
    (re.compile(SITE + r"/dl/index\.json"), f"{GITHUB}/releases/latest/download/index.json"),
    (re.compile(SITE + r"/dl/win/"), f"{GITHUB}/releases/latest/download/"),
    (re.compile(SITE + r"/dl/v\$\{version\}/"), f"{GITHUB}/releases/download/v${{version}}/"),
    (
        re.compile(SITE + r"/dl/\$\{rel\.tag\}/\$\{a\.name\}"),
        f"{GITHUB}/releases/download/${{rel.tag}}/${{a.name}}",
    ),
    (re.compile(SITE + r"/dl/\$\{rel\.tag\}/"), f"{GITHUB}/releases/tag/${{rel.tag}}"),
    (re.compile(SITE + r"/dl/(v[\d.]+)/(?=[\w$-])"), rf"{GITHUB}/releases/download/\1/"),
    (re.compile(SITE + r"/dl/(v[\d.]+)/"), rf"{GITHUB}/releases/tag/\1"),
    (re.compile(SITE + r"/dl/"), f"{GITHUB}/releases/latest"),
    # Android put its files behind the download page's address, which has no such folder here.
    (re.compile(re.escape("${DOWNLOAD_URL}$rawTag/")), "$GITHUB_DOWNLOAD_BASE/$rawTag/"),
    (
        re.compile(
            SITE + r"/(?:docs/)?(own-key|privacy|desktop|cloud|ios|self-hosting)/?(?![\w/])"
        ),
        rf"{GITHUB}/blob/main/docs/\1.md",
    ),
    (re.compile(r"\bcloud\.nanomuse\.cn"), NO_SERVER),
    (re.compile(SITE + r"/?(?=[\"'`])"), GITHUB),
    (
        re.compile(r"nanoMuse-Desktop-"),
        "Puck-Desktop-",
    ),  # the installers; the User-Agent has a slash
    (re.compile(r"nano-muse/nanoMuse(?![\w-])"), REPO),
    (re.compile(WORD + r"(?: Cloud| 云| 雲| クラウド| 클라우드)(?!\w)"), SERVER),
    (re.compile(WORD), NAME),
    (re.compile(r"Puck-Puck\b|AI-Puck(?= Agent)"), NAME),
    # "your Muse", "the Mac's Muse": the agent. Meta's product is named with its maker and stays.
    (
        re.compile(
            r"(?<!Meta's )(?<!Meta’s )(?<!Meta and its )"
            r"(?:(?<=[Yy]our )|(?<='s )|(?<=’s )|(?<=\bits ))Muse(?!\w)"
        ),
        NAME,
    ),
]
COMMENT = {
    ".kt": "//",
    ".swift": "//",
    ".ts": "//",
    ".tsx": "//",
    ".js": "//",
    ".mjs": "//",
    ".py": "#",
    ".toml": "#",
}


def code_part(line: str, mark: str) -> int:
    """Where the comment starts; the whole length when there is none."""
    quote = ""
    i = 0
    while i < len(line):
        c = line[i]
        if c == "\\":
            i += 2
            continue
        if quote:
            if c == quote:
                quote = ""
        elif c in '"`' or (c == "'" and mark == "#"):
            quote = c
        elif line.startswith(mark, i) and (i == 0 or line[i - 1] != ":"):
            return i
        i += 1
    return len(line)


def rebrand(text: str, kind: str) -> str:
    mark = COMMENT.get(kind)
    out = []
    for line in text.splitlines(keepends=True):
        head = line.lstrip()
        if mark and (head.startswith((mark, "* ", "/*")) or head.strip() == "*"):
            out.append(line)
            continue
        cut = code_part(line, mark) if mark else len(line)
        code = line[:cut]
        folders = kind in COMMENT and FOLDER_LINE.search(code)
        if folders:
            code = FOLDER.sub(rf"\1{KEEP}\1", code)
        for pattern, new in RULES:
            code = pattern.sub(new, code)
        out.append(code.replace(KEEP, "nanoMuse") + line[cut:])
    return "".join(out)


def main() -> int:
    check = "--check" in sys.argv
    files = subprocess.run(
        ["git", "ls-files", *TREES], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    changed = 0
    for name in files:
        path = ROOT / name
        if path.suffix not in KINDS or name.startswith(SKIP) or not path.is_file():
            continue
        try:
            old = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        new = rebrand(old, path.suffix)
        if new == old:
            continue
        changed += 1
        if check:
            print(name)
        else:
            path.write_text(new, encoding="utf-8")
    print(f"{changed} files {'to change' if check else 'changed'}")
    return 1 if check and changed else 0


if __name__ == "__main__":
    sys.exit(main())
