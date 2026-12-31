"""``python -m puck_tresor``: the guard, set up from the environment and two key files."""

from __future__ import annotations

import os
import sys
from functools import partial
from pathlib import Path

from puck_proof.box import BoxError
from puck_tresor.bitwarden import BitwardenCli
from puck_tresor.desk import Desk
from puck_tresor.guard import Guard, Limits
from puck_tresor.pair import open_store
from puck_tresor.server import run


def _number(name: str, default: int, most: int) -> int:
    value = int(os.environ.get(name) or default)
    if not 1 <= value <= most:
        raise ValueError(f"{name}: 1 to {most}")
    return value


def main() -> None:
    env = os.environ
    keys = Path(env.get("TRESOR_KEYS", "/run/tresor"))
    try:
        limits = Limits(
            idle_minutes=_number("TRESOR_IDLE_MINUTES", 30, 720),
            max_minutes=_number("TRESOR_MAX_MINUTES", 120, 720),
        )
        per_day = _number("TRESOR_PER_DAY", 10, 100)
        ca = keys / "ca.pem"
        provider = BitwardenCli(
            Path(env.get("TRESOR_DATA", "/data")),
            bw=env.get("TRESOR_BW", "bw"),
            ca_file=str(ca) if ca.is_file() else "",
        )
        desk = Desk(open_store(), provider, partial(Guard, limits=limits), per_day)
        token = (keys / "token").read_text(encoding="ascii").strip()
        run(desk, token, ("0.0.0.0", _number("TRESOR_PORT", 8788, 65535)))
    except BoxError:
        sys.exit(
            "tresor: what is stored does not fit the key file. Put the key back that belongs to "
            "it, or remove the volume and set the Tresor up again."
        )
    except (ValueError, OSError) as exc:
        sys.exit(f"tresor: {exc}")


if __name__ == "__main__":
    main()
