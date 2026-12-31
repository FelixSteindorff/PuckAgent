"""Confirming a purchase or a deletion from another device of the account (docs/hub.md).

* ``confirm.status`` says whether it is set up, by which means, and the key to seal for.
* ``confirm.person`` passes on what the device sealed for this runtime, and the sealed answer
  back. The relay between them can neither read nor make one (nanomuse/confirm.py).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from nanomuse.confirm import ConfirmError
from nanomuse.tresor import TresorError, sealed_message

if TYPE_CHECKING:
    from nanomuse.hub.client import IncomingCall
    from nanomuse.hub.service import HubService

ACTIONS = ("confirm.status", "confirm.person")


async def handle(hub: HubService, call: IncomingCall) -> None:
    confirm = hub.svc.ui.confirm
    if confirm is None or not hub.chats.offered:
        await call.fail("unknown_action", "nothing is confirmed on this computer")
        return
    if call.action == "confirm.status":
        await call.result(await confirm.view())
        return
    try:
        await call.result(await confirm.person(sealed_message(call.args)))
    except (ConfirmError, TresorError) as exc:
        await call.fail(exc.code, "The message could not be read.")


__all__ = ["ACTIONS", "handle"]
