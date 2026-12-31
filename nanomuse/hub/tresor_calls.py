"""The password vault's requests on another device of the account (docs/hub.md).

* ``tresor.status`` says whether a request waits, and the guard's public key.
* ``tresor.person`` passes a message on that the device sealed for the guard, and the sealed
  answer back. Neither the relay nor this runtime can read or make one (tresor/README.md).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from nanomuse.tresor import TresorError, sealed_message

if TYPE_CHECKING:
    from nanomuse.hub.client import IncomingCall
    from nanomuse.hub.service import HubService

ACTIONS = ("tresor.status", "tresor.person")


async def handle(hub: HubService, call: IncomingCall) -> None:
    tresor = getattr(hub.svc, "tresor", None)
    if tresor is None or not hub.chats.offered:
        await call.fail("unknown_action", "this computer has no password vault")
        return
    try:
        if call.action == "tresor.status":
            await call.result(await tresor.view())
        else:
            await call.result(await tresor.person(sealed_message(call.args)))
    except TresorError as exc:
        await call.fail(exc.code, "The password vault did not take it.")


__all__ = ["ACTIONS", "handle"]
