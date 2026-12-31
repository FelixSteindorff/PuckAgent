"""``GET /v1/nudges`` and the ``nudges`` field of ``/v1/me``: no.

Older apps ask this route when they may ask for a star on GitHub. Puck does not ask, so
the relay answers with the switch off and no moment, in the shape apps from before 0.38 read.
A policy an operator stored back then stays in the ``settings`` table and is not served.
"""

from __future__ import annotations

from typing import Any


def policy() -> dict[str, Any]:
    return {
        "version": 1,
        "star": {
            "enabled": False,
            "url": "https://github.com/FelixSteindorff/PuckAgent",
            "moments": {
                "signed_in": False,
                "tasks": [],
                "new_look": False,
                "exhausted": False,
                "days_used": [],
                "goal_done": False,
            },
            "cooldown_days": 365,
            "max_asks": 0,
            "text": "",
            "text_zh": "",
        },
    }
