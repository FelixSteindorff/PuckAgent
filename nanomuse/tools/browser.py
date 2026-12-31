"""Browser tool. The page is summarised for the model as readable text plus a numbered list of
interactive elements; actions refer to those numbers.

Where the page renders is a :class:`~nanomuse.tools.browser_backends.BrowserBackend`: a
Playwright Chromium on the computer (``pip install "nanomuse[browser]" && playwright install
chromium``), with a profile kept under the workspace so logins survive a restart; or the
Puck app's own WebView on the phone, signed in to whatever the user is signed in to.
``backend="auto"`` takes Playwright when it is installed and the phone otherwise.

What the browser shows is also shown to the user: after every action a JPEG frame of the
viewport goes to ``on_frame`` (the app turns that into a live browser card), and the user can
take over — click, type, open a URL — through :meth:`Browser.user_action`, or, on the phone,
by pulling the very same WebView into view. That is how a login happens: the agent stops at
the form, the user signs in, the agent carries on with the page as the user left it.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urljoin, urlparse

from pydantic import BaseModel, PrivateAttr, SecretStr

from nanomuse import unseen
from nanomuse.agent.holds import HAND_OVER_TIMEOUT_S, took_over_note
from nanomuse.links import may_redirect
from nanomuse.logger import logger
from nanomuse.permissions import (
    EACH_TIME,
    Kind,
    amount_said,
    at_till,
    ends_a_deal,
    names_a_loss,
    said_kind,
)
from nanomuse.schema import RiskLevel, ToolResult
from nanomuse.tools import browser_captcha, browser_captcha_audio, browser_login, browser_page
from nanomuse.tools.base import BaseTool, CallAssessment
from nanomuse.tools.browser_backends import (
    PROFILES,
    BrowserBackend,
    BrowserProfile,
    DeviceBackend,
    PlaywrightBackend,
    profile_named,
)
from nanomuse.tools.browser_page import ANNOTATE_JS as _ANNOTATE_JS
from nanomuse.tools.browser_page import FACTS_JS as _FACTS_JS
from nanomuse.tools.browser_page import LABEL_JS as _LABEL_JS
from nanomuse.tools.browser_sites import SignedIn, overview, site_of, valid_site
from nanomuse.tools.web import REDIRECT_REFUSED, _is_private_host, host_of
from nanomuse.workspace import browser_profile, write_inside

if TYPE_CHECKING:
    from nanomuse.llm.base import BaseLLM
    from nanomuse.sentinel.captcha import CaptchaHelp, Permit

# the default (desktop) viewport; the frame the user sees is whatever the backend's profile is
VIEWPORT = PROFILES["desktop"].viewport

# what a fetch hands back to the model at most
FETCH_MAX_HOPS = 5
FETCH_MAX_CHARS = 20_000


def _redirect_target(result: dict[str, Any], base: str) -> str | None:
    """Where a redirect answer points (absolute), or ``None`` for a final answer."""
    status = int(result.get("status") or 0)
    if status not in (301, 302, 303, 307, 308):
        return None
    headers = {str(k).lower(): str(v) for k, v in (result.get("headers") or {}).items()}
    location = headers.get("location", "").strip()
    if not location:
        return None
    return urljoin(str(result.get("url") or base), location)


@dataclass
class BrowserFrame:
    """One picture of the browser, right after something happened."""

    url: str
    title: str
    # a caption for people: "Opened example.com", "Clicked 'Sign in'", "You typed"
    action: str
    jpeg: bytes
    by_user: bool = False
    # the chat this belongs to when known (user actions come from the app, not an agent run)
    thread: str | None = None
    # "playwright" or "device": the app offers the phone's own take-over for the second
    backend: str = ""
    width: int = 0
    height: int = 0
    # shows what the person has typed so far: for their eyes while they have the page
    private: bool = False


class PrivateFill(BaseModel):
    """One value for one field of the page. It does not show in a log, a trace or a ``repr``."""

    ref: str
    value: SecretStr


CHANGED = (
    "the page changed since the person was asked, so nothing was pressed; look at it again with "
    "`extract`"
)
_CONFIRMS = re.compile(
    r"confirm|finish|complete|agree|bestätig|abschließ|fertigstellen|确认|確認|確定|完成|同意",
    re.IGNORECASE,
)


#: on a link: words of the last step, not of the way there
_AT_ONCE = re.compile(
    r"\bnow\b|place|submit|publish|jetzt|pflichtig|absenden|abschicken|veröffentlichen|立即|确认|確定",
    re.IGNORECASE,
)


def _pressed(args: dict[str, Any]) -> tuple[int | None, bool] | None:
    """The element a call would press (None: the one with the focus) and whether by Enter."""
    action = args.get("action")
    try:
        if action == "click":
            return int(args["index"]), False
        if action == "type" and args.get("submit"):
            return int(args["index"]), True
    except (KeyError, TypeError, ValueError):
        return None
    if action == "press":
        key = str(args.get("key") or "Enter").lower()
        if key.endswith(("enter", "return")):
            return None, True
        if key in ("space", " "):
            return None, False
    return None


def press_kind(facts: dict[str, Any] | None, enter: bool) -> Kind:
    """What kind of step pressing this element is. What the page does not tell counts as
    sending; a link that leads somewhere is only a page to open."""
    if facts is None:
        return Kind.SEND
    name = str(facts.get("name") or "")
    # "Continue" on a till may be the purchase; signing in there is not
    till = at_till(
        str(facts.get("around") or ""), str(facts.get("place") or ""), bool(facts.get("pays"))
    ) and (not facts.get("login") or bool(facts.get("pays")))
    if not facts.get("field"):
        known = said_kind(name, till)
        if (
            facts.get("link")
            and known != Kind.DESTROY
            and not (known and (_AT_ONCE.search(name) or ends_a_deal(name)))
        ):
            return Kind.READ  # "Orders", "Post office", "Buy" in a menu
        if till and facts.get("press") and not name:
            return Kind.BUY  # the form of a till goes off with a button that says nothing
        if known:
            return known
        if facts.get("press") and facts.get("post") and not facts.get("login"):
            return Kind.SEND if not name or _CONFIRMS.search(name) else Kind.CHANGE
        return Kind.CHANGE
    if not enter or facts.get("search") or facts.get("login"):
        return Kind.CHANGE
    if known := said_kind(str(facts.get("sends") or ""), till):
        return known
    if facts.get("form") and not facts.get("post") and not facts.get("lines"):
        return Kind.CHANGE if facts.get("sends") else Kind.SEND
    return Kind.SEND


def playwright_available() -> bool:
    return PlaywrightBackend.available()


class Browser(BaseTool):
    name: str = "browser"
    on_call: Literal["too", "only", "never"] = "never"
    description: str = (
        "Control a real web browser to complete tasks on websites (search, read, fill forms, click). "
        "Actions: `navigate` (url), `extract` (read current page + numbered interactive elements), "
        "`click` (index), `type` (index, text, submit=true to press Enter), `press` (key, e.g. 'Enter'), "
        "`hand_over` (reason: open the live browser for the user to sign in, scan a QR code, enter an SMS/email code, solve a CAPTCHA, or confirm payment, then resume automatically when they press Done), "
        "`scroll` (direction up|down), `back`, `wait` (seconds, for a page that is still drawing itself), "
        "`screenshot`, `fetch` (url: GET a URL with the browser's "
        "cookies and return the raw body, a signed-in request without driving the page; method/body "
        "for POST), `profile` (profile: mobile|desktop, or user_agent/width/height: how the browser "
        "presents itself), `close`. After navigate/click/type the tool returns the new page state. "
        "The user watches the browser live in the app and can take over it. Never enter passwords, "
        "one-time codes, CAPTCHAs or payment details yourself: when a page needs a sign-in, a code "
        'or a confirmation only the user can give, call `hand_over` with a short `reason` ("sign in '
        'to Gmail", "enter the code sent by SMS"): the user does it in the browser view, presses '
        "Done, and the tool returns the page as they left it; continue from there. Where there is a "
        "tool `saved_login` and the user asked you to sign in, that comes first. `hand_over` is "
        "for things done on the page; `ask_user` is for an answer in words. If the user takes the "
        "page over themselves, your next action waits until they are done. Leave the browser open "
        "when you finish (no `close` unless asked) so the user can look at or take over the page."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "navigate",
                    "extract",
                    "click",
                    "type",
                    "press",
                    "scroll",
                    "back",
                    "wait",
                    "screenshot",
                    "fetch",
                    "profile",
                    "hand_over",
                    "close",
                ],
            },
            "reason": {
                "type": "string",
                "description": "For hand_over: what the user should do on the page, in their language.",
            },
            "url": {"type": "string"},
            "index": {"type": "integer", "description": "Element number from the last page state."},
            "text": {"type": "string"},
            "submit": {"type": "boolean"},
            "key": {"type": "string"},
            "direction": {"type": "string", "enum": ["up", "down"]},
            "seconds": {"type": "number", "description": "For wait: how long, at most 15."},
            "method": {"type": "string", "description": "For fetch: GET (default) or POST."},
            "body": {"type": "string", "description": "For fetch with POST: the request body."},
            "profile": {"type": "string", "enum": ["mobile", "desktop"]},
            "user_agent": {"type": "string"},
            "width": {"type": "integer"},
            "height": {"type": "integer"},
        },
        "required": ["action"],
    }
    risk: RiskLevel = RiskLevel.MODERATE
    egress: bool = True
    live: bool = True  # a click asked about an hour ago is a click on another page

    headless: bool = True
    timeout_ms: int = 30_000
    workspace: Path = Path("./workspace")
    # "auto" | "playwright" | "device"
    backend_mode: str = "auto"
    # the phone link, for the device backend; set by the app
    link: Any = None
    # the starting profile: "desktop" for Playwright, the phone's own for the device
    default_profile: str = ""
    # the language sites are asked for (a BCP-47 tag, "" for the browser's own); set by the app
    language: Callable[[], str] | None = None
    # receives a BrowserFrame after every action; set by the app
    on_frame: Callable[[BrowserFrame], None] | None = None
    frame_quality: int = 55
    # the holds registry (nanomuse.agent.holds): the tool waits while the user has the page
    holds: Any = None
    hand_over_timeout: float = HAND_OVER_TIMEOUT_S
    # An embedding with a browser of its own (a remote browser service, say) hands the tool a
    # factory: a new session takes the backend it returns instead of Playwright or the phone,
    # and that backend is driven, shown in the app and closed like the two built-in ones. The
    # Sentinel sees every URL either way. A Python integration point, not a setting.
    backend_factory: Callable[[], BrowserBackend] | None = None

    _backend: Any = PrivateAttr(default=None)
    _lock: Any = PrivateAttr(default=None)
    # what the user did since the model last looked at the page
    _user_actions: list[str] = PrivateAttr(default_factory=list)
    # what the element says that the call under way would press
    _facts: dict[str, Any] | None = PrivateAttr(default=None)
    # the host of the page last summarised, for the Sentinel's view of the next action
    _last_host: str | None = PrivateAttr(default=None)
    # the sites where the person typed something since the browser opened: what stands in
    # their fields is the person's and is not told to the model
    _typed_on: set[str] = PrivateAttr(default_factory=set)

    # ------------------------------------------------------------------ lifecycle
    @property
    def profile_dir(self) -> Path:
        """Playwright's persistent profile: cookies and logins, kept beside its files."""
        return browser_profile(self.workspace)

    async def _acquire_backend(self) -> BrowserBackend:
        current = self._backend
        if current is not None and not current.open:
            self._backend = None
            try:
                await current.close()
            except Exception as exc:  # noqa: BLE001
                logger.debug("closing stale browser backend: {}", exc)
        return self._pick_backend()

    def _pick_backend(self) -> BrowserBackend:
        """The backend for a new session. A running one is kept until it is closed."""
        current = self._backend
        if current is not None and current.open:
            return current
        if self.backend_factory is not None:
            supplied = self.backend_factory()
            if not isinstance(supplied, BrowserBackend):
                raise RuntimeError("the browser's backend_factory did not return a BrowserBackend")
            self._backend = supplied
            return supplied
        mode = self.backend_mode
        device_ready = self.link is not None and self.link.browser_device is not None
        if mode == "device" or (mode == "auto" and not playwright_available()):
            if not device_ready:
                raise RuntimeError(
                    "no browser is available: playwright is not installed here and no phone "
                    "with the Puck app is connected"
                    if mode == "auto"
                    else "no phone with the Puck app is connected to lend its browser"
                )
            backend: BrowserBackend = DeviceBackend(
                self.link,
                timeout_s=self.timeout_ms / 1000,
                profile=profile_named(self.default_profile) if self.default_profile else None,
            )
        else:
            if not playwright_available():
                raise RuntimeError(
                    "playwright is not installed. Run: pip install 'nanomuse[browser]' && playwright install chromium"
                )
            backend = PlaywrightBackend(
                self.profile_dir,
                downloads_dir=self.workspace / "downloads",
                headless=self.headless,
                timeout_ms=self.timeout_ms,
                profile=profile_named(self.default_profile or "desktop"),
                locale=self.language() if self.language is not None else "",
            )
        self._backend = backend
        return backend

    @property
    def backend(self) -> BrowserBackend | None:
        return self._backend

    @property
    def backend_kind(self) -> str:
        """Which backend a session would use now: "playwright", "device", an embedding's own
        ("custom" until it is made, then its kind) or ""."""
        if self._backend is not None and self._backend.open:
            return str(self._backend.kind)
        if self.backend_factory is not None:
            return "custom"
        if self.backend_mode == "device":
            return "device" if self.link is not None and self.link.browser_device else ""
        if playwright_available():
            return "playwright"
        return "device" if self.link is not None and self.link.browser_device else ""

    @property
    def lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    @property
    def open(self) -> bool:
        return self._backend is not None and self._backend.open

    @property
    def viewport(self) -> dict[str, int]:
        return self._backend.profile.viewport if self._backend is not None else VIEWPORT

    async def _frame(
        self, backend: BrowserBackend, action: str, by_user: bool = False, thread: str | None = None
    ) -> None:
        if self.on_frame is None:
            return
        try:
            address = await backend.url()
            if not by_user and not await self._url_allowed(address):
                return
            url = unseen.clean(address)
            # whoever has the page sees what they typed; every other picture covers it
            private = by_user and self._persons(thread)
            jpeg = await self._picture(backend, self.frame_quality, private=private)
            title = unseen.clean(await backend.title())
        except Exception as exc:  # noqa: BLE001
            logger.debug("browser frame: {}", exc)
            return
        # given back while the picture was taken: it is nobody's to see any more
        if not jpeg or (private and not self._persons(thread)):
            return
        try:
            self.on_frame(
                BrowserFrame(
                    url,
                    title,
                    action,
                    jpeg,
                    by_user,
                    thread,
                    backend=backend.kind,
                    width=backend.profile.width,
                    height=backend.profile.height,
                    private=private,
                )
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("browser frame listener failed: {}", exc)

    def _persons(self, thread: str | None) -> bool:
        """Whether the person of this chat has the page."""
        return self.holds is not None and self.holds.is_held(
            thread or self.holds.thread(), "browser"
        )

    async def _typed_here(self, backend: BrowserBackend) -> bool:
        return site_of(host_of(await backend.url()) or "") in self._typed_on

    async def _picture(
        self, backend: BrowserBackend, quality: int, *, private: bool = False
    ) -> bytes:
        """A picture of the page. On a site where a person or a vault filled something in,
        the fields are covered, unless it is for the person who has the page."""
        # a page that shows what a vault filled in gets no picture at all, not even a private one
        if await browser_login.shows(backend):
            return b""
        if private or not await self._typed_here(backend):
            data = await backend.screenshot(quality)
        else:
            data = await backend.screenshot_covered(quality)
        return b"" if await browser_login.shows(backend) else data

    async def _label(self, backend: BrowserBackend, index: int) -> str:
        try:
            text = await backend.evaluate(_LABEL_JS, int(index))
        except Exception:  # noqa: BLE001
            return f"[{index}]"
        text = " ".join(unseen.clean(str(text or "")).split())
        return f"'{text[:40]}'" if text else f"[{index}]"

    async def cleanup(self) -> None:
        backend = self._backend
        self._backend = None
        self._typed_on.clear()
        if backend is not None:
            await backend.close()

    # ------------------------------------------------------------------ sentinel
    async def look(self, args: dict[str, Any]) -> None:
        """What stands on the element a click or an Enter would press, read from the page: the
        Sentinel goes by that, not by what the model says about it."""
        self._facts = None
        if (needs := _pressed(args)) is None or not self.open or self._backend is None:
            return
        self._facts = await self._facts_of(self._backend, needs[0])

    async def _facts_of(self, backend: BrowserBackend, index: int | None) -> dict[str, Any] | None:
        try:
            facts = await asyncio.wait_for(backend.evaluate(_FACTS_JS, index), 5)
        except Exception:  # noqa: BLE001 - a page that does not answer
            return None
        return facts if isinstance(facts, dict) else None

    async def _still(self, backend: BrowserBackend, args: dict[str, Any]) -> bool:
        """Whether what is about to be pressed is what was assessed. Only what would be asked
        about every time matters: a page may well redraw a menu."""
        looked, self._facts = self._facts, None
        if looked is None or (needs := _pressed(args)) is None:
            return True
        now = await self._facts_of(backend, needs[0])
        kind = press_kind(now, needs[1])
        return kind not in EACH_TIME or (
            kind == press_kind(looked, needs[1])
            and (now or {}).get("name") == looked.get("name")
            and (now or {}).get("sends") == looked.get("sends")
        )

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        action = args.get("action", "")
        raw_url = str(args.get("url", "")).strip()
        norm_url = raw_url if not raw_url or "://" in raw_url else "https://" + raw_url
        target = host_of(norm_url) if action in ("navigate", "fetch") else self._current_host()
        detail = (
            args.get("url")
            or args.get("text")
            or args.get("index")
            or args.get("key")
            or args.get("profile")
            or ""
        )
        if action == "hand_over":
            return CallAssessment(
                risk=RiskLevel.SAFE,
                egress=False,
                summary=f"browser.hand_over {str(args.get('reason') or '')[:120]}".strip(),
            )
        plain = str(args.get("method") or "GET").upper() == "GET" and not args.get("body")
        address = norm_url if action == "navigate" or (action == "fetch" and plain) else ""
        kind = Kind.READ
        name = amount = ""
        loses = False
        if action == "fetch" and not plain:
            kind = Kind.SEND
        elif action in ("click", "type", "press"):
            kind = Kind.CHANGE
            if (needs := _pressed(args)) is not None and self.open:
                kind = press_kind(self._facts, needs[1])
                facts = self._facts or {}
                name = unseen.clean(str(facts.get("name") or "")).strip()[:80]
                if kind == Kind.DESTROY:
                    loses = names_a_loss(str(facts.get("sends" if facts.get("field") else "name")))
                elif kind == Kind.BUY:
                    amount = amount_said(str(facts.get("around") or ""))[:40]
        typed = action == "type" or (action == "press" and len(str(args.get("key") or "")) == 1)
        return CallAssessment(
            risk=RiskLevel.SENSITIVE if kind in EACH_TIME else RiskLevel.MODERATE,
            kind=kind,
            loses=loses,
            amount=amount,
            # what the model wrote leaves with an address, a text or a request, not with a click
            egress=typed or action in ("navigate", "fetch"),
            egress_target=target,
            # reading a page with a plain GET; a click, a form or a POST never counts as that
            reads_address=address or None,
            opens_for_person=action == "navigate",
            summary=f"browser.{action} {str(detail)[:120]}".strip()
            + (f" “{name}”" if name and action != "type" else "")
            + (f" ({target})" if target and kind in EACH_TIME else ""),
        )

    def _current_host(self) -> str | None:
        return self._last_host

    def current_host(self) -> str | None:
        """The host of the page the agent last looked at."""
        return self._last_host

    # ------------------------------------------------------------------ execution
    async def execute(
        self,
        action: str = "",
        url: str | None = None,
        index: int | None = None,
        text: str | None = None,
        submit: bool = False,
        key: str | None = None,
        direction: str = "down",
        seconds: float | None = None,
        method: str | None = None,
        body: str | None = None,
        profile: str | None = None,
        user_agent: str | None = None,
        width: int | None = None,
        height: int | None = None,
        reason: str | None = None,
        **_: Any,
    ) -> ToolResult:
        if action == "hand_over":
            return await self._hand_over(reason)
        # the user has the page: wait for their Done, then look again before acting
        try:
            async with self._agents_turn():
                result = await self._execute_now(
                    action,
                    url,
                    index,
                    text,
                    submit,
                    key,
                    direction,
                    seconds,
                    method,
                    body,
                    profile,
                    user_agent,
                    width,
                    height,
                )
                result.output = unseen.clean(result.output)
                result.error = unseen.clean(result.error) if result.error else result.error
                return result
        except TimeoutError:
            return ToolResult.fail(
                "the user has the browser in another conversation; try again when they are done"
            )

    @asynccontextmanager
    async def _agents_turn(self) -> AsyncIterator[None]:
        """The page, once no person has it. There is one page for all conversations, so what
        counts is a hold in any of them: nobody else may look at what is being typed."""
        while True:
            if self.holds is not None:
                if await self.holds.wait(self.holds.thread(), "browser"):
                    self._user_actions.append("used the page themselves")
                if await self.holds.wait(None, "browser", timeout=self.hand_over_timeout):
                    self._user_actions.append("used the page themselves")
                    if self.holds.is_held(None, "browser"):
                        raise TimeoutError
            async with self.lock:
                # taken over while this waited for the lock: back to the start
                if self.holds is None or not self.holds.is_held(None, "browser"):
                    yield
                    return

    async def _execute_now(
        self,
        action: str,
        url: str | None,
        index: int | None,
        text: str | None,
        submit: bool,
        key: str | None,
        direction: str,
        seconds: float | None,
        method: str | None,
        body: str | None,
        profile: str | None,
        user_agent: str | None,
        width: int | None,
        height: int | None,
    ) -> ToolResult:
        if action == "close":
            await self.cleanup()
            return ToolResult(output="Browser closed.")
        try:
            backend = await self._acquire_backend()
        except RuntimeError as exc:
            return ToolResult.fail(str(exc))
        try:
            if action == "fetch":
                return await self._fetch(backend, url, method, body)
            if action == "profile":
                return await self._profile(backend, profile, user_agent, width, height)
            return await self._act(
                backend, action, url, index, text, submit, key, direction, seconds
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult.fail(
                f"browser error: {type(exc).__name__}: "
                f"{unseen.clean(' '.join(str(exc).splitlines()[:1]))[:300]}"
            )

    async def _act(
        self,
        backend: BrowserBackend,
        action: str,
        url: str | None,
        index: int | None,
        text: str | None,
        submit: bool,
        key: str | None,
        direction: str,
        seconds: float | None = None,
    ) -> ToolResult:
        await backend.ensure()
        await backend.set_url_guard(self._url_allowed)
        if action == "navigate":
            if not url:
                return ToolResult.fail("`url` is required")
            if not url.lower().startswith(("http://", "https://")):
                url = "https://" + url
            if not await self._url_allowed(url):
                return ToolResult.fail(f"refusing to navigate to a private or local address: {url}")
            await backend.goto(url)
            final_url = await backend.url()
            if not await self._url_allowed(final_url):
                return ToolResult.fail(
                    "refusing a navigation whose final URL is a private or local address: "
                    f"{final_url}"
                )
            await self._frame(backend, f"Opened {host_of(url) or url}")
            return await self._state(backend, brief=True)
        current_url = await backend.url()
        if not await self._url_allowed(current_url):
            return ToolResult.fail(
                f"refusing to operate a page whose URL is a private or local address: {current_url}"
            )
        if action == "extract":
            await self._frame(backend, "Read the page")
            return await self._state(backend, brief=False)
        if action == "click":
            if index is None:
                return ToolResult.fail("`index` is required")
            label = await self._label(backend, int(index))
            if not await self._still(backend, {"action": action, "index": index}):
                return ToolResult.fail(CHANGED)
            await backend.click_element(int(index))
            await backend.settle(self.timeout_ms)
            await self._frame(backend, f"Clicked {label}")
            return await self._state(backend, brief=True)
        if action == "type":
            if index is None or text is None:
                return ToolResult.fail("`index` and `text` are required")
            label = await self._label(backend, int(index))
            if not await self._still(backend, {"action": action, "index": index, "submit": submit}):
                return ToolResult.fail(CHANGED)
            await backend.fill_element(int(index), text)
            if submit:
                await backend.press("Enter")
                await backend.settle(self.timeout_ms)
            await self._frame(backend, f"Typed into {label}" + (" and submitted" if submit else ""))
            return await self._state(backend, brief=True)
        if action == "press":
            if not await self._still(backend, {"action": action, "key": key}):
                return ToolResult.fail(CHANGED)
            await backend.press(key or "Enter")
            await backend.settle(self.timeout_ms)
            await self._frame(backend, f"Pressed {key or 'Enter'}")
            return await self._state(backend, brief=True)
        if action == "scroll":
            step = backend.profile.height * 0.85
            await backend.scroll(-step if direction == "up" else step)
            await self._frame(backend, f"Scrolled {direction}")
            return await self._state(backend, brief=True)
        if action == "back":
            await backend.back()
            await backend.settle(self.timeout_ms)
            await self._frame(backend, "Went back")
            return await self._state(backend, brief=True)
        if action == "wait":
            # a single-page app that draws itself after `load`; capped so a stuck page cannot
            # hold the run
            try:
                pause = float(seconds) if seconds is not None else 2.0
            except (TypeError, ValueError):
                pause = 2.0
            await asyncio.sleep(min(max(pause, 0.5), 15.0))
            await backend.settle(self.timeout_ms)
            await self._frame(backend, "Waited for the page")
            return await self._state(backend, brief=True)
        if action == "screenshot":
            shots = self.workspace / "screenshots"
            shots.mkdir(parents=True, exist_ok=True)
            data = await self._picture(backend, 85)
            if not data:
                return ToolResult.fail(
                    "no picture: the page shows a login that was filled in, or does not answer"
                )
            # two screenshots inside one second (click, then look again) are two pictures:
            # the second takes the next free name, not the first one's file
            stem = time.strftime("%Y%m%d-%H%M%S")
            path = shots / f"{stem}.jpg"
            n = 2
            while path.exists():
                path = shots / f"{stem}-{n}.jpg"
                n += 1
            write_inside(self.workspace, path, data)
            await self._frame(backend, "Took a screenshot")
            return ToolResult(output=f"Screenshot saved to {path}", system=str(path))
        return ToolResult.fail(f"unknown action '{action}'")

    async def _url_allowed(self, url: str) -> bool:
        """Whether a URL is a public network request or an in-memory browser resource."""
        try:
            parsed = urlparse(url)
        except ValueError:
            return False
        scheme = parsed.scheme.lower()
        if scheme == "about":
            return not parsed.netloc and parsed.path in ("blank", "srcdoc")
        if scheme in ("data", "blob"):
            return True
        if scheme not in ("http", "https", "ws", "wss"):
            return False
        host = host_of(url)
        if not host:
            return False
        return not await asyncio.to_thread(_is_private_host, host)

    async def _fetch(
        self, backend: BrowserBackend, url: str | None, method: str | None, body: str | None
    ) -> ToolResult:
        if not url:
            return ToolResult.fail("`url` is required")
        if not url.lower().startswith(("http://", "https://")):
            url = "https://" + url
        # the same guard as web_fetch: the browser's fetch must not reach the machine's own
        # network (loopback, LAN, cloud metadata) on the model's say-so
        host = host_of(url)
        if host is None or await asyncio.to_thread(_is_private_host, host):
            return ToolResult.fail(f"refusing to fetch a private or local address: {url}")
        result = await backend.fetch(url, method=(method or "GET").upper(), body=body)
        # a public page may answer with a redirect into the LAN; each hop gets the same look
        for _ in range(FETCH_MAX_HOPS):
            location = _redirect_target(result, url)
            if location is None:
                break
            next_host = host_of(location)
            if (
                urlparse(location).scheme.lower() not in ("http", "https")
                or next_host is None
                or await asyncio.to_thread(_is_private_host, next_host)
            ):
                return ToolResult.fail(
                    f"refusing to follow a redirect to a private or local address: {location}"
                )
            if not may_redirect(url, location):
                return ToolResult.fail(REDIRECT_REFUSED.format(url=location))
            url = location
            result = await backend.fetch(url, method="GET")
        text = unseen.clean(str(result.get("body") or ""))
        ctype = str((result.get("headers") or {}).get("content-type", ""))
        note = ""
        if len(text) > FETCH_MAX_CHARS:
            note = f"\n... [truncated, {len(text)} chars]"
            text = text[:FETCH_MAX_CHARS]
        head = f"HTTP {result.get('status')} {result.get('url') or url}"
        if ctype:
            head += f" ({ctype.split(';')[0].strip()})"
        return ToolResult(output=f"{head}\n\n{text}{note}")

    async def _profile(
        self,
        backend: BrowserBackend,
        profile: str | None,
        user_agent: str | None,
        width: int | None,
        height: int | None,
    ) -> ToolResult:
        prof: BrowserProfile = profile_named(
            profile or "", user_agent, width, height, base=backend.profile
        )
        await backend.set_profile(prof)
        ua = backend.user_agent or "the browser's own"
        return ToolResult(
            output=f"Profile: {prof.name}, {prof.width}×{prof.height}, user agent {ua}."
        )

    # ------------------------------------------------------------------ the user takes over
    async def _hand_over(self, reason: str | None) -> ToolResult:
        """The agent gives the page to the user (contract C1): a hold goes on with the reason,
        the user does their part and presses Done, and the page comes back as they left it."""
        reason = " ".join(str(reason or "").split())
        if not reason:
            return ToolResult.fail("`reason` is required: say what the user should do on the page")
        if self.holds is None:
            return ToolResult.fail(
                "hand_over is not available here; ask the user with `ask_user` to do it and tell "
                "you when it is done"
            )
        thread = self.holds.thread()
        try:
            async with self._agents_turn():
                backend = await self._acquire_backend()
                await backend.ensure()
                await self._frame(backend, f"Your turn: {reason[:60]}", thread=thread)
        except TimeoutError:
            return ToolResult.fail("the user has the browser in another conversation right now")
        except Exception as exc:  # noqa: BLE001 — the page may not be open yet; the hold still works
            logger.debug("hand_over frame: {}", exc)
        finished = await self.holds.hand_over(
            thread, "browser", reason, timeout=self.hand_over_timeout
        )
        note = took_over_note("browser", finished)
        async with self._agents_turn():
            try:
                backend = await self._acquire_backend()
                await backend.ensure()
                await self._frame(backend, "You handed the page back" if finished else "Live view")
                state = await self._state(backend, brief=True)
            except Exception as exc:  # noqa: BLE001
                return ToolResult(output=note) if finished else ToolResult.fail(f"{note} ({exc})")
        return ToolResult(output=f"{note}\n\n{state.output}", error=state.error)

    async def user_action(
        self,
        action: str,
        thread: str | None = None,
        *,
        x: float | None = None,
        y: float | None = None,
        text: str | None = None,
        key: str | None = None,
        dy: float | None = None,
        url: str | None = None,
    ) -> dict[str, Any]:
        """An action by the user from the app. ``x``/``y`` are fractions of the frame.

        Not reviewed by the Sentinel: it is the user acting, on their own browser, with
        their own hands. What they did is reported to the model the next time it looks.
        """
        async with self.lock:
            backend = await self._acquire_backend()
            await backend.ensure()
            vp = backend.profile.viewport
            if action == "click":
                if x is None or y is None:
                    raise ValueError("click needs x and y")
                px = min(max(float(x), 0.0), 1.0) * vp["width"]
                py = min(max(float(y), 0.0), 1.0) * vp["height"]
                await backend.click_at(px, py)
                await backend.settle(self.timeout_ms)
                caption, note = "You tapped the page", f"clicked at ({int(px)}, {int(py)})"
            elif action == "type":
                if text is None:
                    raise ValueError("type needs text")
                await self._note_typing(
                    backend, secret=bool(await backend.evaluate(browser_page.SECRET_FOCUS_JS))
                )
                await self._type_unseen(backend, text)
                caption, note = "You typed", "typed into the page"
            elif action == "key":
                # one character is typing, not a key to tell anybody about
                typed = len((key or "").strip()) == 1
                if typed:
                    await self._note_typing(
                        backend, secret=bool(await backend.evaluate(browser_page.SECRET_FOCUS_JS))
                    )
                await backend.press(key or "Enter")
                await backend.settle(self.timeout_ms)
                caption, note = (
                    ("You typed", "typed into the page")
                    if typed
                    else (f"You pressed {key or 'Enter'}", f"pressed {key or 'Enter'}")
                )
            elif action == "scroll":
                await backend.scroll(float(dy if dy is not None else 600))
                caption, note = "You scrolled", "scrolled"
            elif action == "back":
                await backend.back()
                await backend.settle(self.timeout_ms)
                caption, note = "You went back", "went back a page"
            elif action == "navigate":
                if not url:
                    raise ValueError("navigate needs a url")
                if not url.lower().startswith(("http://", "https://")):
                    url = "https://" + url
                await backend.goto(url)
                caption, note = (
                    f"You opened {host_of(url) or url}",
                    f"opened {host_of(url) or 'a page'}",
                )
            elif action == "look":
                caption, note = "Live view", ""
            elif action == "take_over":
                # the user has the page from here on (a hold goes on in the service)
                caption, note = "You have the page", ""
            elif action == "handed_back":
                # the take-over sheet closed: the user drove the page themselves
                caption, note = "You handed the page back", "used the page in the app"
                if backend.kind == "device":
                    # typed on the phone itself, where nothing counts along
                    self._typed_on.add(site_of(host_of(await backend.url()) or ""))
            else:
                raise ValueError(f"unknown action '{action}'")
            if note:
                self._user_actions.append(note)
                logger.info("browser: user {}", note)
            await self._frame(backend, caption, by_user=True, thread=thread)
            where = {"url": await backend.url(), "title": await backend.title()}
            return {name: unseen.clean(value) for name, value in where.items()}

    # ------------------------------------------------------------------ the page as controls
    async def _note_typing(self, backend: BrowserBackend, *, secret: bool) -> None:
        host = host_of(await backend.url()) or ""
        self._typed_on.add(site_of(host))
        if secret:
            try:
                await asyncio.to_thread(SignedIn(self.profile_dir).add, host)
            except OSError as exc:
                logger.debug("browser sites: {}", exc)

    @staticmethod
    async def _type_unseen(backend: BrowserBackend, text: str) -> None:
        try:
            await backend.type_text(text)
        except Exception:  # noqa: BLE001 - its words could quote what was typed
            raise RuntimeError("the page did not take the text") from None

    def _note_user(self, note: str) -> None:
        if note not in self._user_actions:
            self._user_actions.append(note)

    async def user_page(self) -> dict[str, Any]:
        """The page as controls, for the person who has it (see ``browser_page``)."""
        async with self.lock:
            if not self.open:
                raise LookupError("the browser is not open right now; open a URL first")
            assert self._backend is not None
            return dict(unseen.clean_all(await browser_page.read(self._backend)))

    async def user_page_action(
        self,
        action: str,
        *,
        ref: str = "",
        text: str = "",
        values: Sequence[int] = (),
        key: str = "",
        enter: bool = False,
        url: str = "",
    ) -> dict[str, Any]:
        """What the person did with one control; answers with the page afterwards. An element
        that is gone is no error: the answer carries a ``note`` and the page as it is now."""
        note = ""
        async with self.lock:
            if not self.open and action != "navigate":
                raise LookupError("the browser is not open right now; open a URL first")
            backend = await self._acquire_backend()
            await backend.ensure()
            try:
                if action == "fill":
                    await self._write_unseen(backend, ref, text, enter=enter)
                elif action == "click":
                    await browser_page.press(backend, ref)
                elif action == "select":
                    await self._note_typing(backend, secret=False)
                    await browser_page.choose(backend, ref, list(values))
                elif action == "key":
                    await browser_page.key(backend, key, ref)
                elif action == "back":
                    await backend.back()
                elif action == "reload":
                    await backend.goto(await backend.url())
                elif action == "navigate":
                    if not url:
                        raise ValueError("navigate needs a url")
                    await backend.goto(url if "://" in url else "https://" + url)
                else:
                    raise ValueError(f"unknown action '{action}'")
            except browser_page.PageChanged as exc:
                note = str(exc)
            self._note_user("used the page themselves")
            await backend.settle(min(self.timeout_ms, 10_000))
            page = await browser_page.read(backend)
        return {**unseen.clean_all(page), "note": note}

    async def captcha_here(self) -> dict[str, Any] | None:
        """The captcha on the page, for the person who has it: whose it is, whether it has a
        version to listen to, and whether that can be brought to them (``listen``)."""
        async with self.lock:
            page = self._backend.page if self.open else None
            found = await browser_captcha.find(page) if page is not None else None
            if found is None:
                return None
            return {
                "provider": found.provider,
                "audio": found.audio,
                "listen": browser_captcha_audio.can_listen(found),
            }

    async def captcha_listen(self, *, another: bool = False) -> browser_captcha_audio.Heard:
        """The recording of the captcha, for the person who has the page and nobody else."""
        async with self.lock:
            page = self._backend.page if self.open else None
            if page is None:
                return {"outcome": "none", "sound": ""}
            self._note_user("used the page themselves")
            return await browser_captcha_audio.listen(page, another=another)

    async def captcha_answer(self, text: str) -> browser_captcha_audio.Heard:
        """What the person heard, typed into the captcha."""
        async with self.lock:
            page = self._backend.page if self.open else None
            if page is None:
                return {"outcome": "gone", "sound": ""}
            self._note_user("used the page themselves")
            return await browser_captcha_audio.answer(page, text)

    async def captcha_turn(
        self,
        rules: CaptchaHelp,
        permit: Permit,
        llm: BaseLLM,
        *,
        vision: bool = True,
        thread: str | None = None,
    ) -> browser_captcha.Outcome:
        """Help with the captcha on the page: in the agent's turn, or with ``thread`` for the
        person of that chat, who has the page and pressed the button."""
        async with self.lock if thread is not None else self._agents_turn():
            if self.open and not (
                thread is not None or await self._url_allowed(await self._backend.url())
            ):
                raise PermissionError("refusing to operate a page on a private or local address")
            if self.open and await browser_login.shows(self._backend):
                # its pictures go to a model
                return browser_captcha.Outcome("unsupported")
            result = await browser_captcha.help_with(
                self, rules, permit, llm, vision=vision, describe=thread is not None
            )
            if self.open and result.tries:
                await self._frame(
                    self._backend, "Tried the captcha", by_user=thread is not None, thread=thread
                )
            return result

    async def _write_unseen(
        self,
        backend: BrowserBackend,
        ref: str,
        value: str,
        *,
        enter: bool = False,
        origin: str = "",
    ) -> None:
        doc, n = browser_page.parse_ref(ref)
        secret = await backend.evaluate_doc(doc, browser_page.SECRET_JS, {"doc": doc, "n": n})
        await self._note_typing(backend, secret=bool(secret))
        await browser_page.write(backend, ref, value, enter=enter, origin=origin)

    async def fill_private(self, fields: Sequence[PrivateFill], *, origin: str) -> None:
        """Write values straight into fields of the page, for a vault.

        ``fields`` name elements by the refs :meth:`user_page` gives; ``purpose`` there says
        which one takes the user name, the password or the code. ``origin`` is the site the
        values belong to (``https://example.org``): each value is written only if the document
        with its field has exactly this origin at that moment, else ``PermissionError``.

        Until this returns no picture is taken and nothing is read from the page, by the agent,
        the person's view or anything else: all of them need the lock it holds. Nothing is sent
        off here; that is a click of its own. Afterwards the fields count as typed by the
        person, so the model is told that they are filled and not with what. No error, log
        line or audit entry holds a value.
        """
        if not re.fullmatch(r"https?://[^/\s?#@]+", origin):
            raise ValueError("origin must be a scheme and a host")
        async with self.lock:
            if not self.open:
                raise LookupError("the browser is not open right now")
            assert self._backend is not None
            for item in fields:
                await self._write_unseen(
                    self._backend, item.ref, item.value.get_secret_value(), origin=origin
                )

    async def fill_login(self, what: str, give: browser_login.Give) -> str:
        """Fill in a login or a one-time code from the vault and send it, in the agent's turn
        (see ``browser_login``). How it went, in one word; :class:`browser_login.LoginRefused`
        when nothing was written."""
        async with self._agents_turn():
            backend = self._backend
            if not self.open or backend.kind != "playwright":
                raise browser_login.LoginRefused(
                    "Open the sign-in page in the `browser` first."
                    if self.backend_kind == "playwright"
                    else "This works only in the server's own browser, not in one on a phone."
                )
            await backend.set_url_guard(self._url_allowed)
            if not await self._url_allowed(await backend.url()):
                raise browser_login.LoginRefused("The page is on a private or local address.")
            await self._note_typing(backend, secret=False)
            try:
                how = await browser_login.fill(backend, what, give)
            except browser_login.LoginRefused:
                raise
            except Exception as exc:  # noqa: BLE001 - its words could quote what was written
                logger.warning("browser login: {}", type(exc).__name__)
                raise browser_login.LoginRefused(
                    "Filling in did not work. Look at the page."
                ) from None
            if not backend.open:
                return "closed"
            if how in ("sent", "still"):
                await self._note_typing(backend, secret=True)
            if (await backend.url()).startswith("chrome-error:"):
                return f"away {backend.kept_from}".strip()
            await self._frame(backend, "Filled in a saved login")
            return how

    # ------------------------------------------------------------------ signed-in sites
    @asynccontextmanager
    async def _profile_open(self) -> AsyncIterator[BrowserBackend]:
        """The browser with its cookies; started for this alone, it is closed again."""
        async with self.lock:
            was_open = self.open
            backend = await self._acquire_backend()
            await backend.ensure()
            try:
                yield backend
            finally:
                if not was_open:
                    await self.cleanup()

    async def signed_in_sites(self) -> list[dict[str, Any]] | None:
        """The sites that keep something in this browser, those with a sign-in first. None
        when the browser cannot say, as the phone's own cannot."""
        if self.backend_kind != "playwright" or not self.profile_dir.is_dir():
            return [] if self.backend_kind == "playwright" else None
        async with self._profile_open() as backend:
            hosts = await backend.cookie_hosts()
        return None if hosts is None else overview(hosts, SignedIn(self.profile_dir).all())

    async def sign_out_site(self, site: str) -> None:
        """Delete what a site keeps in this browser, its sign-in included."""
        if not valid_site(site):
            raise ValueError("that is no site")
        async with self._profile_open() as backend:
            await backend.forget_site(site)
            SignedIn(self.profile_dir).remove(site)

    async def _state(self, backend: BrowserBackend, brief: bool) -> ToolResult:
        url = await backend.url()
        if not await self._url_allowed(url):
            return ToolResult.fail(
                f"refusing a navigation whose final URL is a private or local address: {url}"
            )
        max_text = 3000 if brief else 9000
        max_elements = 60 if brief else 150
        elements = await backend.evaluate(_ANNOTATE_JS, max_elements) or []
        typed_here = await self._typed_here(backend)
        text = await backend.evaluate(browser_page.TEXT_JS, typed_here)
        text = " ".join(str(text).split()) if text else ""
        text = unseen.clean(text)
        if len(text) > max_text:
            text = text[:max_text] + f" ... [truncated, {len(text)} chars]"
        self._last_host = host_of(url) if url else None
        lines = []
        if self._user_actions:
            done = "; ".join(self._user_actions[-8:])
            self._user_actions.clear()
            lines += [
                f"Note: the user took over the browser in the app and {done}. "
                "Continue from the page as it is now; do not redo what they did.",
                "",
            ]
        captcha = await browser_captcha.find(backend.page) if backend.page is not None else None
        if captcha is not None:
            whose = "" if captcha.provider in ("picture", "other") else f" ({captcha.provider})"
            lines += [f"Note: there is a captcha on this page{whose}.", ""]
        lines += [
            f"URL: {url}",
            f"Title: {await backend.title()}",
            "",
            "## Page text",
            text,
            "",
            "## Interactive elements",
        ]
        for e in elements:
            e = unseen.clean_all(e)
            desc = (
                f"[{e['i']}] <{e['tag']}{(' type=' + e['type']) if e['type'] else ''}> "
                f"{e['text'][:80]}"
            )
            if e.get("href"):
                desc += f" → {e['href'][:120]}"
            if e.get("filled"):
                shown = "" if typed_here else str(e.get("value") or "")[:80]
                desc += f" = {shown!r}" if shown else " (filled in)"
            lines.append(desc)
        if not elements:
            lines.append("(none)")
        return ToolResult(output="\n".join(lines))


__all__ = ["VIEWPORT", "Browser", "BrowserFrame", "PrivateFill", "playwright_available"]
