"""Connecting a service to the account's server from another of its devices (docs/hub.md).

The phone shows the catalogue and the vendor's sign-in page; the connection itself, its key and
its token belong to the runtime that does the work, so they are made and kept here. A sign-in
comes back to an address on the phone itself, which hands the whole address on: the code in it is
worth nothing without the secret half that never leaves this runtime.

* ``connector.list`` answers what the web app's page gets, the services of one's own included.
* ``connector.start`` connects one, or answers with the page to sign in at.
* ``connector.finish`` takes the address the vendor sent the phone back to.
* ``connector.remove`` disconnects one.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from nanomuse.connector_check import ConnectFailed
from nanomuse.connectors import SignInFailed
from nanomuse.logger import logger

if TYPE_CHECKING:
    from nanomuse.hub.client import IncomingCall
    from nanomuse.hub.service import HubService

ACTIONS = ("connector.list", "connector.start", "connector.finish", "connector.remove")
_LOOPBACK = re.compile(r"http://(localhost|127\.0\.0\.1):\d{4,5}")


class ConnectorEndpoint:
    def __init__(self, hub: HubService):
        self.hub = hub

    async def handle(self, call: IncomingCall) -> None:
        if not self.hub.chats.offered:
            await call.fail("unknown_action", "this computer is not the account's server")
            return
        try:
            result = await self._answer(call)
        except SignInFailed as exc:
            logger.warning("connector for {}: {} {}", call.sender_name, exc.reason, exc)
            await call.fail(f"sign_in_{exc.reason}", exc.text)
        except ConnectFailed as exc:
            logger.warning("connector for {}: {} {}", call.sender_name, exc.reason, exc)
            await call.fail(f"connect_{exc.reason}", exc.text)
        except KeyError:
            await call.fail("not_found", "no such connector")
        except (ValueError, RuntimeError) as exc:
            await call.fail("failed", str(exc))
        except Exception as exc:  # noqa: BLE001 - whatever the service answered
            logger.warning("connector for {}: {}", call.sender_name, exc)
            await call.fail("failed", "The service did not answer as expected.")
        else:
            await call.result(result)

    async def _answer(self, call: IncomingCall) -> dict[str, Any]:
        connections = self.hub.svc.connections
        text = {k: v.strip() for k, v in call.args.items() if isinstance(v, str)}
        # a sign-in is finished by the device that started it
        session = f"hub:{call.sender_id}"
        if call.action == "connector.list":
            return dict(await connections.connectors_list())
        if call.action == "connector.finish":
            return {"connected": await connections.finish_sign_in(text.get("url", ""), session)}
        connector_id = text.get("id", "")
        self.hub.svc.app.audit.record(
            "hub_call", action=call.action, sender=call.sender_name, summary=connector_id[:80]
        )
        if call.action == "connector.remove":
            return {"removed": await connections.remove_mcp(connector_id)}
        back = text.get("origin", "")
        if back and not _LOOPBACK.fullmatch(back):
            raise ValueError("A sign-in from a device comes back to that device itself")
        return dict(
            await connections.connect_service(
                connector_id,
                address=text.get("address", ""),
                key=text.get("key", ""),
                client_id=text.get("client_id", ""),
                client_secret=text.get("client_secret", ""),
                access="write" if text.get("access") == "write" else "",
                origin=back,
                session=session,
            )
        )


__all__ = ["ACTIONS", "ConnectorEndpoint"]
