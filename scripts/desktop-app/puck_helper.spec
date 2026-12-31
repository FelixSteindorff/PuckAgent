# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the helper of the thin desktop app (nanomuse/helper): one folder with a
`puck-helper` executable. No agent, no server and no model code in it.

Built by scripts/desktop-app/build-helper.py, which looks at the result as well.
"""

import os
from pathlib import Path

from PyInstaller.utils.hooks import copy_metadata

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))

datas = [
    (os.path.join(ROOT, "nanomuse", "version.json"), "nanomuse"),
    (os.path.join(ROOT, "LICENSE"), "."),
]
# with each package its licence
for package in (
    "annotated-types",
    "loguru",
    "pydantic",
    "pydantic-core",
    "typing-extensions",
    "typing-inspection",
    "websockets",
):
    datas += copy_metadata(package)

# PyInstaller follows every import it can read, also those only for type checkers and those inside
# functions the helper never calls. The agent stays out; build-helper.py looks whether it did.
AGENT = [
    f"nanomuse.{name}"
    for name in (
        "agent", "app", "calendar", "cloud", "connectors", "contacts", "goals", "llm", "memory",
        "phone", "search", "sentinel", "server", "skills", "social", "telemetry", "triggers", "ui",
        "vault",
    )
]
AGENT += [
    f"nanomuse.tools.{path.stem}"
    for path in Path(ROOT, "nanomuse", "tools").glob("*.py")
    if path.stem not in ("__init__", "base", "files", "shell")
]
LIBRARIES = [
    "PIL", "charset_normalizer", "cryptography", "fastapi", "httpx", "lxml", "mcp", "mss", "numpy",
    "openai", "playwright", "primp", "pytest", "python_socks", "tkinter", "uvloop",
]

a = Analysis(
    [os.path.join(ROOT, "nanomuse", "helper", "__main__.py")],
    pathex=[ROOT],
    datas=datas,
    excludes=[*AGENT, *LIBRARIES],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="puck-helper", upx=False, console=True)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="puck-helper")
