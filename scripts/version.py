#!/usr/bin/env python3
"""Puck's version and build number: one source, ``nanomuse/version.json``, for everything.

    python scripts/version.py                          # say what it is
    python scripts/version.py build [--for server,ios] # the next build, for a test delivery
    python scripts/version.py version 1.2.0 [--for …]  # a new version, with the next build
    python scripts/version.py base 1.0.13              # after a merge: the nanoMuse it rests on
    python scripts/version.py sync                     # write the source into every other file
    python scripts/version.py --check                  # do they all agree? exits 1 when not
    python scripts/version.py package | tag            # 1.1.0+18 for folders, 1.1.0_18 for images

``version`` is x.y.z: x a rebuild, y new functions, z fixes only. ``build`` goes up by one with
every delivery and is never set back; the server, the web app, Linux and the iPhone carry the same
one for the same commit. ``builds`` says which build each of them got last: a delivery that leaves
one out (``--for``) leaves its number there, so nobody is told about a build that does not exist for
their device. ``--at N`` takes a later number when Apple already knows the next one.

The relay's own version (``cloud/nanomuse_cloud/__init__.py``) is the version of its protocol and is
not touched: ``scripts/release-bump.sh relay <old> <new>`` moves it.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SOURCE = "nanomuse/version.json"
COPY = "android/src/ios/NanoMuse/Resources/version.json"
# in the source and not in the apps' strings: scripts/puck_brand.py puts our name into those
BASE_NAME = "nanoMuse"
PLATFORMS = ("server", "linux", "ios")
# nanoMuse stopped at 59 in the tree Puck started from and goes on counting by itself. Android
# refuses to install a lower code over a higher one, so ours is the build number well above it.
ANDROID_OFFSET = 1000

Rule = tuple[str, str, int]  # pattern with one group before and one after, value, how often


def load(root: Path = ROOT) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((root / SOURCE).read_text(encoding="utf-8"))
    return data


def parts(version: str) -> tuple[int, int, int]:
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
    if not m:
        raise SystemExit(f"not a version: {version} (x.y.z)")
    return int(m[1]), int(m[2]), int(m[3])


def package(v: dict[str, Any]) -> str:
    """For folders and packages. After a plus, because 1.1.0-18 would be older than 1.1.0."""
    return f"{v['version']}+{v['build']}"


def image_tag(v: dict[str, Any]) -> str:
    """The same for a Docker tag, which may not hold a plus."""
    return f"{v['version']}_{v['build']}"


def android_code(v: dict[str, Any]) -> int:
    return ANDROID_OFFSET + int(v["build"])


def rules(v: dict[str, Any]) -> dict[str, list[Rule]]:
    """Every line outside the source that names the version, the build or the base."""
    version, build, base = v["version"], str(v["build"]), v["base"].split()[-1]
    npm: list[Rule] = [(r'(\A\{\n(?:  .*\n)*?  "version": ")[^"]+(",)', version, 1)]
    lock: list[Rule] = [
        *npm,
        (r'(\n    "": \{\n(?:      .*\n)*?      "version": ")[^"]+(",)', version, 1),
    ]
    return {
        "nanomuse/__init__.py": [(r'(?m)(^__version__ = ")[^"]+("$)', version, 1)],
        "pyproject.toml": [(r'(?m)(^version = ")[^"]+("$)', version, 1)],
        "CITATION.cff": [
            (r"(?m)(^version: )\S+($)", version, 1),
            (r"(?m)(^    version: )\S+($)", base, 1),
        ],
        "NOTICE": [(r"(Puck is a modified version of nanoMuse )\S+(\n)", base, 1)],
        "README.md": [(r"(nano-muse/nanoMuse\) )\d+\.\d+\.\d+( and shares)", base, 1)],
        "docs/readme/PUCK_de.md": [(r"(nano-muse/nanoMuse\) )\d+\.\d+\.\d+(\.)", base, 1)],
        "cloud/nanomuse_cloud/console/app.js": [(r'(const VERSION = ")[^"]+(";)', version, 1)],
        "web/package.json": npm,
        "web/package-lock.json": lock,
        "harness/desktop/package.json": npm,
        "harness/desktop/package-lock.json": lock,
        "harness/desktop/electron-builder.yml": [(r'(\n  bundleVersion: ")[^"]+(")', build, 1)],
        "harness/dsh-nanomuse/package.json": npm,
        "server/docker-compose.yml": [
            (r"(image: puck-app:)\S+(\n)", image_tag(v), 1),
            (r"(image: puck-relay:)\S+(\n)", image_tag(v), 1),
        ],
        "android/src/android/app/build.gradle.kts": [
            (r"(\bversionCode = )\d+(\n)", str(android_code(v)), 1),
            (r'(\bversionName = ")[^"]+(")', version, 1),
        ],
        "android/src/ios/Minis.xcodeproj/project.pbxproj": [
            (r"(\bMARKETING_VERSION = )[^;]+(;)", version, 0),
            (r"(\bCURRENT_PROJECT_VERSION = )[^;]+(;)", build, 0),
        ],
    }


def derived(v: dict[str, Any], root: Path = ROOT) -> tuple[dict[str, str], list[str]]:
    """What each file must read, for the files that do not read so now, and what is wrong."""
    wrong: list[str] = []
    out: dict[str, str] = {}
    for name, subs in rules(v).items():
        text = old = (root / name).read_text(encoding="utf-8")
        for pattern, value, times in subs:
            # a function, so that a value starting with a digit is not read as a group number
            text, n = re.subn(pattern, lambda m, value=value: m[1] + value + m[2], text)
            if n == 0 or (times and n != times):
                wrong.append(f"{name}: {n} places match /{pattern}/, expected {times or 'some'}")
        if text != old:
            out[name] = text
    source = (root / SOURCE).read_text(encoding="utf-8")
    copy = root / COPY
    if not copy.is_file() or copy.read_text(encoding="utf-8") != source:
        out[COPY] = source
    return out, wrong


def faults(v: dict[str, Any]) -> list[str]:
    """What is wrong with the source itself."""
    out = []
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(v.get("version"))):
        out.append(f"{SOURCE}: version is not x.y.z")
    if not re.fullmatch(rf"{BASE_NAME} \d+\.\d+\.\d+", str(v.get("base"))):
        out.append(f"{SOURCE}: base is not {BASE_NAME} x.y.z")
    build, builds = v.get("build"), v.get("builds")
    if not isinstance(build, int) or not isinstance(builds, dict) or set(builds) != set(PLATFORMS):
        return [*out, f"{SOURCE}: build is a number and builds names {', '.join(PLATFORMS)}"]
    if max(builds.values()) != build:
        out.append(f"{SOURCE}: build {build} was made for no device (builds: {builds})")
    return out


def sync(root: Path = ROOT, *, check: bool = False) -> list[str]:
    """Write the source into the other files, or only say which do not agree. Returns their names;
    raises when a file changed its shape, before anything is written."""
    v = load(root)
    out, wrong = derived(v, root)
    wrong = [*faults(v), *wrong]
    if wrong:
        raise SystemExit("\n".join(wrong))
    if not check:
        for name, text in out.items():
            (root / name).write_text(text, encoding="utf-8")
    return list(out)


def move(v: dict[str, Any], *, version: str = "", at: int = 0, only: str = "") -> dict[str, Any]:
    """The source after the next delivery."""
    new = dict(v, builds=dict(v["builds"]))
    if version:
        if parts(version) <= parts(v["version"]):
            raise SystemExit(f"{version} is not newer than {v['version']}")
        new["version"] = version
    new["build"] = at or v["build"] + 1
    if new["build"] <= v["build"]:
        raise SystemExit(f"build {at} is not after {v['build']}: a build number is never set back")
    chosen = [p.strip() for p in only.split(",") if p.strip()] or list(PLATFORMS)
    for p in chosen:
        if p not in PLATFORMS:
            raise SystemExit(f"unknown device {p}: {', '.join(PLATFORMS)}")
        new["builds"][p] = new["build"]
    return new


def write(v: dict[str, Any], root: Path = ROOT) -> None:
    (root / SOURCE).write_text(json.dumps(v, indent=2) + "\n", encoding="utf-8")
    sync(root)


def date_released(root: Path = ROOT) -> None:
    path = root / "CITATION.cff"
    today = datetime.date.today().isoformat()
    text = re.sub(r"(?m)^date-released: .*$", f"date-released: {today}", path.read_text("utf-8"))
    path.write_text(text, encoding="utf-8")


def say(v: dict[str, Any]) -> str:
    left = [p for p in PLATFORMS if v["builds"][p] != v["build"]]
    skipped = f" (not for {', '.join(left)})" if left else ""
    return f"Puck {v['version']}, build {v['build']}{skipped}, based on {v['base']}"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("command", nargs="?", default="show")
    ap.add_argument("value", nargs="?", default="")
    ap.add_argument("--for", dest="only", default="", metavar="server,linux,ios")
    ap.add_argument("--at", type=int, default=0, metavar="N")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    v = load()
    if a.check:
        off = sync(check=True)
        for name in off:
            print(f"{name}: does not say {package(v)}; run python scripts/version.py sync")
        print(say(v))
        return 1 if off else 0
    if a.command == "build":
        write(move(v, at=a.at, only=a.only))
    elif a.command == "version":
        parts(a.value)
        write(move(v, version=a.value, at=a.at, only=a.only))
        date_released()
    elif a.command == "base":
        parts(a.value)
        write(dict(v, base=f"{BASE_NAME} {a.value}"))
    elif a.command == "sync":
        sync()
    elif a.command == "package":
        print(package(v))
        return 0
    elif a.command == "tag":
        print(image_tag(v))
        return 0
    elif a.command == "for":  # the scripts that build one device's app ask first
        if v["builds"].get(a.value) != v["build"]:
            print(
                f"build {v['build']} leaves out {a.value}; see scripts/version.py", file=sys.stderr
            )
            return 1
        return 0
    elif a.command != "show":
        ap.error(f"unknown command {a.command}")
    print(say(load()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
