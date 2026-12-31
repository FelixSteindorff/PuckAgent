#!/usr/bin/env python3
"""Puck's name on nanoMuse's tree. Idempotent: run it again after every merge from upstream.

    python scripts/puck_brand.py            # apply
    python scripts/puck_brand.py --check    # report only; exits 1 when something is left

It changes the words people read, never what programs compare: identifiers, notification names,
User-Agent values, file paths, the relay protocol and the Python package keep upstream's names, so
that merges stay small and older clients keep working. Notices of authorship stay as they are.

It also takes out again what a merge brings back of nanoMuse's own pages (GONE).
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

#: The guides somebody with a Puck reads. The rest of docs/ is nanoMuse's own: its history, its
#: research, its plans and its releases, which happened under that name.
GUIDES = (
    "android",
    "app",
    "avatar",
    "browser",
    "calls",
    "channels",
    "cli",
    "cloud",
    "coding-agents",
    "configuration",
    "deployment",
    "desktop",
    "device",
    "every-device",
    "glossary",
    "gui",
    "harness",
    "hub",
    "ios",
    "models",
    "own-key",
    "privacy",
    "private-relay",
    "self-hosting",
    "sentinel",
    "services",
    "sync",
    "troubleshooting",
    "web",
)

#: Pages only about nanoMuse: its site and promo film, its groups and its public relay, the list for
#: its first release, and its README in nine languages. Puck has none of these.
GONE = (
    "docs/community.md",
    "docs/images/community",
    "docs/launch-checklist.md",
    "docs/readme/README_*.md",
    "docs/trial.md",
    "docs/zh/community.md",
    "docs/zh/trial.md",
    "site",
)

TREES = [
    ".github/ISSUE_TEMPLATE",
    "website/.vitepress",
    "Dockerfile",
    "docker-compose.yml",
    "pyproject.toml",
    ".env.example",
    "cloud/.env.example",
    "cloud/Dockerfile",
    "cloud/README.md",
    "cloud/docker-compose.yml",
    "cloud/pyproject.toml",
    "harness/README.md",
    "harness/desktop/electron-builder.yml",
    "harness/dsh-nanomuse/cordis.patch.yml",
    "harness/dsh-nanomuse/package.json",
    "harness/dsh-nanomuse/presets",
    "scripts/self-host.sh",
    *(f"docs/{folder}{page}.md" for folder in ("", "zh/") for page in GUIDES),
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
    ".mts",
    ".vue",
    ".toml",
    ".yml",
    ".sh",
    ".example",  # .env.example; its comments are the manual, so they are changed too
    "Dockerfile",
}
SKIP = (
    "nanomuse/server/static/",
    "cloud/nanomuse_cloud/console/admin/",  # built from cloud/console/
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
    # what Puck is based on is said with upstream's name
    "nanomuse/version.json",
    "android/src/ios/NanoMuse/Resources/version.json",
    "tests/test_version.py",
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
#: Who wrote it, what Puck is based on, and nanoMuse's own issues: upstream's name is the right one.
UPSTREAM = re.compile(
    r"(?:[Bb]ased|[Bb]uilt) on \[?nanoMuse\b|(?:baut auf|basa en|fondé sur|основанная на|基于|以) nanoMuse"
    r"|nanoMuse(?= を土台|를 기반)|nanoMuse(?= (?:[Cc]ontributors\b|贡献者))|the nanoMuse(?= community ·)"
    r"|nano-muse/nanoMuse(?=/(?:issues|pull|discussions|commit)/\w)"
)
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
    (re.compile(r"\bcloud\.nanomuse\.cn(?!\.caddy)"), NO_SERVER),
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
#: What only a settings file says.
SETTINGS = [
    # Nobody is invited to upstream's demo; scripts/self-host.sh fills in the relay's own console.
    (re.compile(SITE + r"/web/\?invite="), ""),
    (re.compile(SITE + r"/docs/?(?=[\"'`])"), f"{GITHUB}/tree/main/docs"),
]
#: What only a guide says: the files of the apps and the folder a clone of this repository makes.
GUIDE = [
    (
        re.compile(r"(?<![/.\w])nanomuse\.cn/dl/(?:win/)?(?=index\.json|\W|$)"),
        "releases/latest/download/",
    ),
    (re.compile(r"\bnanoMuse(?=\.(?:app|AppImage)\b)"), NAME),
    (re.compile(r"(?<=dist/)nanoMuse(?=-)|(?<=/opt/)nanoMuse(?=/)"), NAME),
    (
        re.compile(r"(?<=cd )nanoMuse\b|(?<=/path/to/)nanoMuse(?=/)|(?<=~/src/)nanoMuse\b"),
        "PuckAgent",
    ),
]
EXTRA = {".example": SETTINGS, ".toml": SETTINGS, ".md": GUIDE}
#: Every rule needs one of these; most lines have none.
HINT = re.compile(r"[Mm]use|Puck-Puck|AI-Puck|\$rawTag")
COMMENT = {
    ".kt": "//",
    ".swift": "//",
    ".ts": "//",
    ".tsx": "//",
    ".js": "//",
    ".mjs": "//",
    ".mts": "//",
    ".vue": "//",
    ".py": "#",
    ".toml": "#",
    ".yml": "#",
    "Dockerfile": "#",
}


def kind_of(path: Path) -> str:
    return path.name if path.name == "Dockerfile" else path.suffix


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
    off = False
    for line in text.splitlines(keepends=True):
        if "<!-- puck-brand:" in line:  # a guide's passage about nanoMuse itself: off … on
            off = "puck-brand: off" in line
        if off:
            out.append(line)
            continue
        # A stored name that programs compare: this one line keeps it.
        if "puck-brand: keep" in line or not HINT.search(line):
            out.append(line)
            continue
        head = line.lstrip()
        if mark and (head.startswith((mark, "* ", "/*")) or head.strip() == "*"):
            out.append(line)
            continue
        if kind == ".md" and re.search(WORD, line) and re.search(r"\bPuck\b", line):
            out.append(line)  # one that tells the two apart
            continue
        cut = code_part(line, mark) if mark else len(line)
        code = line[:cut]
        folders = kind in COMMENT and FOLDER_LINE.search(code)
        if folders:
            code = FOLDER.sub(rf"\1{KEEP}\1", code)
        code = UPSTREAM.sub(lambda m: m[0].replace("nanoMuse", KEEP), code)
        for pattern, new in (*EXTRA.get(kind, ()), *RULES):
            code = pattern.sub(new, code)
        out.append(code.replace(KEEP, "nanoMuse") + line[cut:])
    return "".join(out)


def tracked(*paths: str) -> list[str]:
    return subprocess.run(
        ["git", "ls-files", *paths], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()


def main() -> int:
    check = "--check" in sys.argv
    files = tracked(*TREES)
    changed = 0
    for name in tracked(*GONE):
        path = ROOT / name
        if not path.is_file():
            continue
        changed += 1
        if check:
            print(f"{name} (nanoMuse's own page, to be removed)")
        else:
            path.unlink()
    for name in files:
        path = ROOT / name
        if kind_of(path) not in KINDS or name.startswith(SKIP) or not path.is_file():
            continue
        try:
            old = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        new = rebrand(old, kind_of(path))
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
