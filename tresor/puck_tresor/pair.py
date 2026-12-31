"""``python -m puck_tresor.pair``: a code to set the guard up or to change how it is approved.

Printed where the command was typed, which takes access to the server. It is in no log, and on
disk only encrypted in the guard's own volume, which Puck has no part in.
"""

from __future__ import annotations

import os
import re
import secrets
import sys
import time
from pathlib import Path

from puck_proof.box import Store

FILE = "pairing"
MINUTES = 10
# 80 bits: too many to try. Without the letters that look or sound like another sign
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ALIKE = str.maketrans({"O": "0", "I": "1", "L": "1", "U": "V"})


def tidy(code: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", code.upper()).translate(_ALIKE)


def new_code(store: Store, now: float | None = None) -> str:
    code = "".join(secrets.choice(ALPHABET) for _ in range(16))
    until = (time.time() if now is None else now) + MINUTES * 60
    store.write(FILE, {"code": code, "until": until})
    return "-".join(code[i : i + 4] for i in range(0, 16, 4))


def open_store(env: dict[str, str] | None = None) -> Store:
    env = dict(os.environ) if env is None else env
    folder = Path(env.get("TRESOR_KEYS", "/run/tresor"))
    try:
        key = (folder / "key").read_bytes().strip()
    except OSError:
        raise ValueError(f"cannot read {folder / 'key'}") from None
    return Store(Path(env.get("TRESOR_DATA", "/data")), key)


if __name__ == "__main__":
    try:
        code = new_code(open_store())
    except (ValueError, OSError) as exc:
        sys.exit(f"tresor: {exc}")
    print(code)
    print(
        f"\nThe code works once within {MINUTES} minutes. Type it into Puck's web app under\n"
        "Connections, Passwords, or into the iPhone app under Connectors, Passwords.\n"
        "Never into the chat.",
        file=sys.stderr,
    )
