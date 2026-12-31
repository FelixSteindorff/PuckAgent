"""``python -m puck_voice``: one door for Puck's server, no other."""

from __future__ import annotations

import os
import sys

from aiohttp import web
from loguru import logger

from puck_voice.app import make_app

if __name__ == "__main__":
    logger.remove()
    # Pipecat's own lines name addresses and are for looking for faults only
    logger.add(sys.stderr, level=os.environ.get("PUCK_VOICE_LOG", "WARNING"))
    web.run_app(
        make_app(os.environ.get("PUCK_VOICE_ADDRESS", "")),
        port=int(os.environ.get("PUCK_VOICE_PORT", "8791")),
        print=None,
        access_log=None,
    )
