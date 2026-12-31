"""Calls with Puck from a device that reaches this server only over the hub (docs/hub.md).

The sound goes straight between the device and the voice service; only what sets the connection
up and what happens on the call goes this way. It is the same call as the web app's
(nanomuse/server/call_link.py), so the two cannot differ.

* ``call.begin`` begins one, ``call.again`` finds the way of the sound again after a loss.
* ``call.watch`` tells what happens on it.
* ``call.output``, ``call.yes``, ``call.no`` and ``call.end`` are the headphones, the two buttons
  and hanging up.
"""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from nanomuse.hub.client import HubError
from nanomuse.server.call_link import CallRefused, note_refusal

if TYPE_CHECKING:
    from nanomuse.hub.client import IncomingCall
    from nanomuse.hub.service import HubService

ACTIONS = (
    "call.begin",
    "call.again",
    "call.watch",
    "call.output",
    "call.yes",
    "call.no",
    "call.end",
)
#: one ``call.watch`` lasts this long at most; the relay ends any call after 15 minutes
WATCH_S = 10 * 60.0
_REFUSED = {
    "service": "The voice service does not answer. Is it switched on, and VOICE_ADDRESS set?",
    "listen": "Choose a model for recognising speech first",
    "speak": "Choose a voice first",
    "busy": "The voice service has no free line",
}


class VoiceCallEndpoint:
    def __init__(self, hub: HubService):
        self.hub = hub
        #: the call begun from here and the device it belongs to; nobody else acts on it
        self._mine = ("", "")

    @property
    def offered(self) -> bool:
        svc = self.hub.svc
        return self.hub.chats.offered and bool(
            getattr(svc, "call_link", None) and svc.call_link.url
        )

    async def handle(self, call: IncomingCall) -> None:
        if not self.offered:
            self._note(call, HubError("unknown_action", ""))
            await call.fail("unknown_action", "no calls can be made with this server")
            return
        try:
            result = await self._answer(call)
        except HubError as exc:
            self._note(call, exc)
            await call.fail(exc.code, exc.message)
        except CallRefused as exc:
            self._note(call, exc)
            await call.fail(exc.code, _REFUSED.get(exc.code, exc.code))
        except KeyError as exc:
            self._note(call, exc)
            await call.fail("over", "This call is over")
        else:
            await call.result(result)

    @staticmethod
    def _note(call: IncomingCall, exc: Exception) -> None:
        # the others come late as a matter of course, when the call has just ended
        if call.action in ("call.begin", "call.again"):
            note_refusal(call.action.removeprefix("call."), exc)

    async def _answer(self, call: IncomingCall) -> dict[str, Any]:
        link, args = self.hub.svc.call_link, call.args
        if call.action == "call.begin":
            return await self._begin(call)
        call_id = str(args.get("call") or "")
        if (call_id, call.sender_id) != self._mine:
            raise KeyError(call_id)
        if call.action == "call.watch":
            return await self._watch(call, call_id)
        if call.action == "call.again":
            return {"sdp": await link.again(call_id, self._sdp(call), self._host())}
        on = link.call(call_id)
        if call.action == "call.output":
            on.output(*(args.get(k) is True for k in ("private", "away", "confirming")))
        elif call.action == "call.end":
            on.hang_up()
        elif call.action == "call.no":
            return {"ok": on.no(str(args.get("card") or ""))}
        else:
            try:
                ok = on.yes(str(args.get("card") or ""), str(args.get("seen") or ""))
            except ValueError as exc:  # it takes more than a yes; the question waits in the app
                return {"ok": False, "error": getattr(exc, "code", "failed"), "message": str(exc)}
            return {"ok": ok}
        return {"ok": True}

    async def _begin(self, call: IncomingCall) -> dict[str, Any]:
        svc, args = self.hub.svc, call.args
        sdp = self._sdp(call)
        await self.hub.chats._account(call)
        epoch = self.hub.account_epoch
        thread = await self.hub.chats.thread_of(call)
        if self.hub.account_epoch != epoch or thread is None:
            raise HubError("not_ready", "This chat belongs to another account")
        try:
            made = await svc.call_link.begin(
                thread.id,
                sdp,
                str(args.get("language") or "")[:20],
                args.get("private") is True,
                self._host(),
            )
        except ValueError as exc:
            refused = HubError("busy", str(exc))
            refused.where = "the chat belongs to another device"
            raise refused from None
        self._mine = (made["id"], call.sender_id)
        return {"call": made["id"], "sdp": made["sdp"]}

    @staticmethod
    def _sdp(call: IncomingCall) -> str:
        sdp = call.args.get("sdp")
        if not isinstance(sdp, str) or not sdp.strip() or len(sdp) > 64_000:
            raise HubError("usage", "sdp is required")
        return sdp

    def _host(self) -> str:
        """The device does not say where it found this server, because it did not look for it.
        ``VOICE_ADDRESS`` goes before this one."""
        return urlsplit(self.hub.settings.server.share_url).hostname or ""

    async def _watch(self, call: IncomingCall, call_id: str) -> dict[str, Any]:
        """What happens on the call as ``event`` frames, first how it stands now."""
        svc = self.hub.svc
        deadline = time.monotonic() + WATCH_S
        queue = svc.bus.subscribe()
        try:
            stands = svc.call_link.stands(call_id)
            while True:
                for news in stands:
                    if news["state"] == "end":
                        return {"state": "end", "reason": news["reason"]}
                    await call.event({"stage": "call", **news})
                stands = []
                if not svc.bus.subscribed(queue):  # a burst dropped it: listen again, catch up
                    queue = svc.bus.subscribe()
                    stands = svc.call_link.stands(call_id)
                    continue
                left = deadline - time.monotonic()
                if left <= 0:
                    return {"state": "on"}
                try:
                    msg = await asyncio.wait_for(queue.get(), min(left, 5))
                except TimeoutError:
                    continue
                if msg.get("kind") == "call" and msg.get("id") == call_id:
                    stands = [{k: v for k, v in msg.items() if k not in ("kind", "id", "thread")}]
        finally:
            svc.bus.unsubscribe(queue)


__all__ = ["ACTIONS", "VoiceCallEndpoint"]
