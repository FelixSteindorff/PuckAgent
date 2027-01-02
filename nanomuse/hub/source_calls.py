"""What Puck may read, seen and changed from another device of the account (docs/hub.md).

* ``source.list`` answers what the web app's page gets: the groups, their sources, what was chosen.
* ``source.set`` chooses for one source, or for ``group:<id>``.
* ``source.seen`` says that the person read what an update took over.
* ``source.keep`` says for how many days what the iPhone told is kept; ``source.forget`` deletes
  what there is of one source.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from nanomuse.hub.client import IncomingCall
    from nanomuse.hub.service import HubService

ACTIONS = ("source.list", "source.set", "source.seen", "source.keep", "source.forget")


class SourceEndpoint:
    def __init__(self, hub: HubService):
        self.hub = hub

    async def handle(self, call: IncomingCall) -> None:
        if not self.hub.chats.offered:
            await call.fail("unknown_action", "this computer is not the account's server")
            return
        try:
            result = self._answer(call)
        except KeyError:
            await call.fail("not_found", "no such source")
        except ValueError as exc:
            await call.fail("failed", str(exc))
        else:
            await call.result(result)

    def _answer(self, call: IncomingCall) -> dict[str, Any]:
        connections = self.hub.svc.connections
        if call.action == "source.list":
            return dict(connections.sources_view())
        if call.action == "source.seen":
            return dict(connections.sources_seen())
        if call.action == "source.keep":
            self.hub.svc.phone_inbox.set_keep(call.args.get("days"))
            return dict(connections.sources_view())
        if call.action == "source.forget":
            self.hub.svc.phone_inbox.forget(str(call.args.get("id") or ""))
            return dict(connections.sources_view())
        source, reach = (str(call.args.get(k) or "")[:120] for k in ("id", "reach"))
        self.hub.svc.app.audit.record(
            "hub_call", action=call.action, sender=call.sender_name, summary=f"{source}: {reach}"
        )
        return dict(connections.set_source(source, reach))


__all__ = ["ACTIONS", "SourceEndpoint"]
