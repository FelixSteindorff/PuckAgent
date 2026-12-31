"""Where the browser tool's pages actually render: a Playwright Chromium on the computer, or
the app's own WebView on the phone.

The tool (:mod:`nanomuse.tools.browser`) speaks to one :class:`BrowserBackend` and never to
Playwright or the phone directly, so the page summary, the numbered elements, the frames the
user watches and the Sentinel's view of an action are the same on both.

Two backends:

* :class:`PlaywrightBackend` — Chromium through Playwright, with a **persistent profile**
  under the workspace, so a login made once (by the user taking over) is still there after
  a restart.
* :class:`DeviceBackend` — the Android app's offscreen WebView, reached through the phone
  link (``browser`` requests over the app's WebSocket). Its cookies are the phone's: what
  the user is signed in to on the phone, the agent is too.

Both take a :class:`BrowserProfile` — user agent and viewport — with ``mobile`` and
``desktop`` presets, and can ``fetch`` a URL with the page's cookies (rung two of the ladder:
a signed-in request without driving the screen).
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import os
import re
import socket
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any
from urllib.parse import urlparse

from nanomuse import apart, unseen
from nanomuse.background import spawn
from nanomuse.logger import logger
from nanomuse.tools import browser_page, virtual_display
from nanomuse.workspace import copy_inside

if TYPE_CHECKING:
    from nanomuse.phone.link import PhoneLink


#: windows a page may open before the oldest is closed
MAX_WINDOWS = 5


# ---------------------------------------------------------------------- profiles
@dataclass(frozen=True)
class BrowserProfile:
    """How the browser presents itself: user agent and viewport."""

    name: str
    width: int
    height: int
    user_agent: str = ""  # empty: the backend's own default
    mobile: bool = False
    scale: float = 1.0

    @property
    def viewport(self) -> dict[str, int]:
        return {"width": self.width, "height": self.height}


DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36"
)
MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Mobile Safari/537.36"
)

PROFILES: dict[str, BrowserProfile] = {
    "desktop": BrowserProfile("desktop", 1280, 900, DESKTOP_UA, mobile=False),
    "mobile": BrowserProfile("mobile", 412, 915, MOBILE_UA, mobile=True, scale=2.0),
}


def profile_named(
    name: str = "",
    user_agent: str | None = None,
    width: int | None = None,
    height: int | None = None,
    base: BrowserProfile | None = None,
) -> BrowserProfile:
    """A preset by name, optionally with fields overridden (that makes it ``custom``)."""
    prof = PROFILES.get(name) or base or PROFILES["desktop"]
    changes: dict[str, Any] = {}
    if user_agent:
        changes["user_agent"] = user_agent
    if width:
        changes["width"] = max(320, min(int(width), 3840))
    if height:
        changes["height"] = max(320, min(int(height), 4320))
    if changes:
        prof = replace(prof, name="custom", **changes)
    return prof


# ---------------------------------------------------------------------- the interface
class BrowserBackend(ABC):
    """One browser page, wherever it renders. All coordinates are CSS pixels of the viewport."""

    kind: str = ""
    profile: BrowserProfile = PROFILES["desktop"]

    @property
    def page(self) -> Any:
        """The Playwright page, for what needs its frames; None on a backend without one."""
        return None

    @property
    def user_agent(self) -> str:
        """The user agent sites are told; empty: the browser's own."""
        return self.profile.user_agent

    @property
    @abstractmethod
    def open(self) -> bool:
        """A page exists right now."""

    @abstractmethod
    async def ensure(self) -> None:
        """Open the browser and a page if there is none."""

    @abstractmethod
    async def goto(self, url: str) -> None: ...

    async def set_url_guard(self, guard: Callable[[str], Awaitable[bool]]) -> None:
        """Install a last-moment network URL guard when the backend supports interception."""
        return None

    @abstractmethod
    async def evaluate(self, js: str, arg: Any = None) -> Any:
        """Run ``(js)(arg)`` in the page and return its JSON-able result."""

    @abstractmethod
    async def click_at(self, x: float, y: float) -> None: ...

    @abstractmethod
    async def type_text(self, text: str) -> None:
        """Type into whatever has the focus."""

    @abstractmethod
    async def press(self, key: str) -> None: ...

    @abstractmethod
    async def scroll(self, dy: float) -> None: ...

    @abstractmethod
    async def back(self) -> None: ...

    @abstractmethod
    async def screenshot(self, quality: int = 55) -> bytes:
        """The viewport as JPEG."""

    async def screenshot_covered(self, quality: int = 55) -> bytes:
        """The viewport as JPEG with the fields covered, for a page somebody typed in. No
        picture at all when they cannot be covered."""
        await self.evaluate(browser_page.COVER_JS, browser_page.FILLED)
        try:
            return await self.screenshot(quality)
        finally:
            await self.evaluate(browser_page.UNCOVER_JS)

    @abstractmethod
    async def url(self) -> str: ...

    @abstractmethod
    async def title(self) -> str: ...

    @abstractmethod
    async def settle(self, timeout_ms: int) -> None:
        """Wait for a navigation that an action may have started."""

    @abstractmethod
    async def fetch(
        self,
        url: str,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        body: str | None = None,
    ) -> dict[str, Any]:
        """A request with the page's cookies. ``{"status", "headers", "body", "url"}``."""

    @abstractmethod
    async def set_profile(self, profile: BrowserProfile) -> None: ...

    @abstractmethod
    async def close(self) -> None: ...

    # ------------------------------------------------------------------ the page as controls
    # What nanomuse.tools.browser_page needs beyond the above. As written here it covers the
    # page itself; a backend that can reach into a page's frames does so.
    def only(self, at_home: Callable[[str], bool]) -> AbstractAsyncContextManager[None]:
        """Meanwhile the browser reaches the hosts ``at_home`` says yes to and no others."""
        raise NotImplementedError("this browser cannot be kept to one site")

    async def evaluate_frames(self, js: str, arg: Any = None) -> list[tuple[str, Any]]:
        """``js`` in the page (its key is "") and in every frame, by the ref of its place."""
        return [("", await self.evaluate(js, arg))]

    async def evaluate_doc(self, doc: str, js: str, arg: Any = None) -> Any:
        """``js`` in the one frame that shows the document ``doc``; None when none does."""
        return await self.evaluate(js, arg)

    async def click_doc(self, doc: str, arg: dict[str, Any]) -> bool:
        """Press the element ``arg`` names; False when it is gone."""
        point = await self.evaluate(browser_page.POINT_JS, arg)
        if not point:
            return False
        if point.get("free"):
            await self.click_at(float(point["x"]), float(point["y"]))
            return True
        return bool(await self.evaluate(browser_page.PRESS_JS, arg))

    def take_dialogs(self) -> list[str]:
        """What the page said in message boxes since the last time."""
        return []

    async def cookie_hosts(self) -> list[str] | None:
        """The hosts that keep cookies here; None when this backend cannot say."""
        return None

    async def forget_site(self, site: str) -> None:
        """Delete what ``site`` and the hosts under it keep here."""
        raise NotImplementedError("this browser keeps its sign-ins itself")

    # ------------------------------------------------------------------ shared behaviour
    async def click_element(self, index: int) -> None:
        """Click a numbered element: scroll it into view, then click its centre."""
        rect = await self.evaluate(_CENTER_JS, int(index))
        if not rect:
            raise LookupError(f"element [{index}] is no longer on the page")
        await self.click_at(float(rect["x"]), float(rect["y"]))

    async def fill_element(self, index: int, text: str) -> None:
        """Put ``text`` into a numbered field the way a framework notices (native setter +
        input events); falls back to typing when the element is not a plain field."""
        ok = await self.evaluate(_FILL_JS, {"index": int(index), "text": text})
        if not ok:
            await self.click_element(index)
            await self.type_text(text)


# The centre of element [i] in viewport CSS pixels, after scrolling it into view.
_CENTER_JS = """
(i) => {
  const e = document.querySelector('[data-om-idx="' + i + '"]');
  if (!e) return null;
  e.scrollIntoView({block: 'center', inline: 'center'});
  const r = e.getBoundingClientRect();
  return {x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height};
}
"""

# Fill a field so React/Vue/Angular see it: focus, set through the prototype's own setter,
# then fire input + change. Returns false for anything that is not a field (a contenteditable
# gets execCommand, which most editors listen to).
_FILL_JS = """
({index, text}) => {
  const e = document.querySelector('[data-om-idx="' + index + '"]');
  if (!e) return false;
  e.scrollIntoView({block: 'center', inline: 'center'});
  e.focus();
  const tag = e.tagName.toLowerCase();
  if (tag === 'input' || tag === 'textarea') {
    const proto = tag === 'input' ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
    setter.call(e, text);
    e.dispatchEvent(new Event('input', {bubbles: true}));
    e.dispatchEvent(new Event('change', {bubbles: true}));
    return true;
  }
  if (tag === 'select') {
    const opt = Array.from(e.options).find(o => o.value === text || o.text.trim() === text);
    if (!opt) return false;
    e.value = opt.value;
    e.dispatchEvent(new Event('change', {bubbles: true}));
    return true;
  }
  if (e.isContentEditable) {
    document.execCommand('selectAll', false, null);
    document.execCommand('insertText', false, text);
    return true;
  }
  return false;
}
"""


class _KeptAway(Exception):
    """A host that is out of reach while a login is filled in."""


class _PinnedPublicSocksProxy:
    """A loopback SOCKS5 proxy that connects only to the public address it validated.

    Chromium normally resolves a name after a route handler has approved it. A DNS answer
    can change between those two steps. The proxy resolves once, rejects the whole answer
    set if any address is not globally routable, then gives ``open_connection`` the numeric
    address with ``AI_NUMERICHOST``. TLS still runs end to end in Chromium, with the original
    host name and certificate checks intact.
    """

    def __init__(self) -> None:
        self._server: asyncio.Server | None = None
        self.blocked_target = ""
        # while a login is filled in: whether a host may be reached, and the last one refused
        self.only: Callable[[str], bool] | None = None
        self.kept_from = ""
        self._open: dict[asyncio.StreamWriter, str] = {}

    @property
    def url(self) -> str:
        sockets = self._server.sockets if self._server is not None else None
        if not sockets:
            raise RuntimeError("browser network proxy is not running")
        port = int(sockets[0].getsockname()[1])
        return f"socks5://127.0.0.1:{port}"

    async def start(self) -> None:
        if self._server is None:
            self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        self.blocked_target = ""

    def keep_to(self, at_home: Callable[[str], bool]) -> None:
        """Only these hosts from now on; connections to others end."""
        self.only, self.kept_from = at_home, ""
        for writer, host in list(self._open.items()):
            if not at_home(host):
                writer.close()

    def _home(self, host: str) -> None:
        if self.only is not None and not self.only(host):
            raise _KeptAway

    async def _open_public(
        self, host: str, port: int
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        normalized = host.rstrip(".").lower()
        if normalized == "localhost" or normalized.endswith((".local", ".internal", ".localhost")):
            raise PermissionError(f"private or local address: {host}")

        loop = asyncio.get_running_loop()
        infos = await loop.getaddrinfo(
            host,
            port,
            family=socket.AF_UNSPEC,
            type=socket.SOCK_STREAM,
            proto=socket.IPPROTO_TCP,
        )
        endpoints: list[tuple[socket.AddressFamily, str]] = []
        for family, _kind, _proto, _name, sockaddr in infos:
            address = str(sockaddr[0]).split("%", 1)[0]
            ip = ipaddress.ip_address(address)
            if (
                not ip.is_global
                or ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_reserved
                or ip.is_multicast
                or ip.is_unspecified
            ):
                raise PermissionError(f"private or local address: {host}")
            endpoint = (family, str(ip))
            if endpoint not in endpoints:
                endpoints.append(endpoint)
        if not endpoints:
            raise OSError(f"no address for {host}")

        last_error: OSError | None = None
        for endpoint_family, address in endpoints:
            try:
                return await asyncio.open_connection(
                    address,
                    port,
                    family=endpoint_family,
                    flags=socket.AI_NUMERICHOST,
                )
            except OSError as exc:
                last_error = exc
        assert last_error is not None
        raise last_error

    @staticmethod
    async def _reply(writer: asyncio.StreamWriter, status: int) -> None:
        writer.write(b"\x05" + bytes([status]) + b"\x00\x01\x00\x00\x00\x00\x00\x00")
        await writer.drain()

    @staticmethod
    async def _relay(
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
        remote_reader: asyncio.StreamReader,
        remote_writer: asyncio.StreamWriter,
    ) -> None:
        async def copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            while data := await reader.read(64 * 1024):
                writer.write(data)
                await writer.drain()

        tasks = {
            asyncio.create_task(copy(client_reader, remote_writer)),
            asyncio.create_task(copy(remote_reader, client_writer)),
        }
        _done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        remote_writer: asyncio.StreamWriter | None = None
        try:
            version, method_count = await asyncio.wait_for(reader.readexactly(2), timeout=10)
            methods = await asyncio.wait_for(reader.readexactly(method_count), timeout=10)
            if version != 5 or 0 not in methods:
                writer.write(b"\x05\xff")
                await writer.drain()
                return
            writer.write(b"\x05\x00")
            await writer.drain()

            version, command, _reserved, address_kind = await asyncio.wait_for(
                reader.readexactly(4), timeout=10
            )
            if version != 5 or command != 1:
                await self._reply(writer, 7)
                return
            if address_kind == 1:
                host = str(ipaddress.ip_address(await reader.readexactly(4)))
            elif address_kind == 3:
                size = (await reader.readexactly(1))[0]
                host = (await reader.readexactly(size)).decode("idna")
            elif address_kind == 4:
                host = str(ipaddress.ip_address(await reader.readexactly(16)))
            else:
                await self._reply(writer, 8)
                return
            port = int.from_bytes(await reader.readexactly(2), "big")
            if not host or not port:
                await self._reply(writer, 8)
                return

            try:
                self._home(host)
                remote_reader, remote_writer = await self._open_public(host, port)
                # it may have begun while the name was looked up
                self._home(host)
            except _KeptAway:
                self.kept_from = host
                await self._reply(writer, 2)
                return
            except PermissionError:
                self.blocked_target = f"{host}:{port}"
                await self._reply(writer, 2)
                return
            except OSError:
                await self._reply(writer, 4)
                return
            self._open[remote_writer] = host
            await self._reply(writer, 0)
            await self._relay(reader, writer, remote_reader, remote_writer)
        except (asyncio.IncompleteReadError, ConnectionError, TimeoutError, UnicodeError):
            return
        finally:
            if remote_writer is not None:
                self._open.pop(remote_writer, None)
                remote_writer.close()
                try:
                    await remote_writer.wait_closed()
                except OSError:
                    pass
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


# ---------------------------------------------------------------------- playwright
def _tells(file: Path) -> bool:
    """Whether a download shows a login that was filled in. Looks at the first 20 MB."""
    with file.open("rb") as raw:
        return unseen.holds(raw.read(20_000_000).decode("utf-8", "replace"))


def _keep_nothing_typed(profile_dir: Path) -> None:
    """Switch off the ordinary browser's own memory for forms and passwords. It would write what
    a person types, a code from a message included, into the profile and suggest it later. The
    list of visited pages goes too: a title can show what was typed. *Back* needs neither."""
    file = profile_dir / "Default" / "Preferences"
    try:
        prefs = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        prefs = {}
    except (OSError, ValueError) as exc:
        logger.warning("browser preferences could not be read: {}", type(exc).__name__)
        prefs = {}
    wanted: dict[str, Any] = {
        "autofill": {"profile_enabled": False, "credit_card_enabled": False},
        "credentials_enable_service": False,
        "profile": {"password_manager_enabled": False},
        "history": {"saving_disabled": True},
    }
    before = json.dumps(prefs)
    for key, value in wanted.items():
        if isinstance(value, dict):
            old = prefs.get(key)
            prefs[key] = {**(old if isinstance(old, dict) else {}), **value}
        else:
            prefs[key] = value
    if json.dumps(prefs) != before:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(prefs), encoding="utf-8")


class _ProfileLock:
    """One browser with a window per profile, also across containers that share the folder.

    Chromium leaves a lock that names its machine. A container that was replaced has another
    name, so the next Chromium would take the profile for one in use elsewhere and not start.
    The lock held here ends with the process that holds it: whoever has it knows that a mark
    from another machine is left over.
    """

    NAME = "puck.lock"
    MARKS = ("SingletonLock", "SingletonSocket", "SingletonCookie")

    def __init__(self, profile_dir: Path) -> None:
        self.profile_dir = profile_dir
        self._file: IO[bytes] | None = None

    async def acquire(self, wait_s: float = 5.0) -> None:
        if self._file is not None:
            return
        try:
            import fcntl
        except ImportError:  # Windows: Chromium's lock there ends with the process
            return
        lock: Any = fcntl  # its names are unknown where the types are those of Windows
        file = (self.profile_dir / self.NAME).open("ab")
        deadline = asyncio.get_running_loop().time() + wait_s
        while True:
            try:
                lock.flock(file, lock.LOCK_EX | lock.LOCK_NB)
                break
            except BlockingIOError:
                if asyncio.get_running_loop().time() >= deadline:
                    file.close()
                    raise RuntimeError(
                        "the browser's profile is in use by another running copy of the app"
                    ) from None
                await asyncio.sleep(0.2)
            except OSError as exc:  # a file system without locks
                logger.debug("browser profile lock: {}", exc)
                file.close()
                return
        self._file = file
        self._clear_left_over()

    def _clear_left_over(self) -> None:
        try:
            # "<host name>-<process id>"
            host = os.readlink(self.profile_dir / self.MARKS[0]).rpartition("-")[0]
        except OSError:
            return
        if host == socket.gethostname():
            return  # Chromium looks itself whether that process still runs
        for name in self.MARKS:
            (self.profile_dir / name).unlink(missing_ok=True)

    def release(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None


class PlaywrightBackend(BrowserBackend):
    """Chromium through Playwright, with a persistent profile so logins survive restarts.

    With ``headless=False`` it is the ordinary browser with a window: on the desktop when there
    is one, else on a virtual screen (Xvfb). It then names itself as what it is, without the
    desktop profile's user agent. Where neither exists it runs headless.
    """

    kind = "playwright"

    def __init__(
        self,
        profile_dir: Path,
        headless: bool = True,
        timeout_ms: int = 30_000,
        profile: BrowserProfile | None = None,
        locale: str = "",
        downloads_dir: Path | None = None,
    ):
        self.locale = locale
        self.profile_dir = profile_dir
        if not headless and not (virtual_display.has_screen() or virtual_display.available()):
            logger.warning(
                "browser.headless=false needs a screen: install Xvfb. The browser runs headless."
            )
            headless = True
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.profile = profile or PROFILES["desktop"]
        # where a file the page offers ends up: <workspace>/downloads
        self.downloads_dir = downloads_dir or profile_dir.parent / "downloads"
        self._pw: Any = None
        self._context: Any = None
        self._page: Any = None
        # the open pages, the one in front last
        self._watched: list[Any] = []
        self._dialogs: list[str] = []
        self._url_guard: Callable[[str], Awaitable[bool]] | None = None
        self._guard_installed = False
        self._blocked_url = ""
        self._network_proxy = _PinnedPublicSocksProxy()
        self._display: virtual_display.VirtualDisplay | None = None
        self._profile_lock = _ProfileLock(profile_dir)

    @property
    def user_agent(self) -> str:
        """The user agent sites are told; empty: the browser's own."""
        ua = self.profile.user_agent
        return "" if not self.headless and ua == DESKTOP_UA else ua

    @staticmethod
    def available() -> bool:
        try:
            import playwright  # noqa: F401
        except ImportError:
            return False
        return True

    @property
    def page(self) -> Any:
        return self._page

    @property
    def open(self) -> bool:
        return self._page is not None and not self._page.is_closed()

    async def ensure(self) -> None:
        if self.open:
            return
        from playwright.async_api import async_playwright

        if self._pw is None:
            self._pw = await async_playwright().start()
        if self._context is None:
            self.profile_dir.mkdir(parents=True, exist_ok=True)
            try:
                env = await self._prepare_window()
                await self._network_proxy.start()
                self._context = await self._pw.chromium.launch_persistent_context(
                    str(self.profile_dir),
                    headless=self.headless,
                    viewport=self.profile.viewport,
                    env=env,
                    user_agent=self.user_agent or None,
                    is_mobile=self.profile.mobile,
                    has_touch=self.profile.mobile,
                    device_scale_factor=self.profile.scale,
                    locale=self.locale or None,
                    # calls between browsers would go past the proxy, straight out over UDP. The
                    # first name is Chromium's, the second its headless build's
                    args=[
                        "--webrtc-ip-handling-policy=disable_non_proxied_udp",
                        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                    ],
                    proxy={"server": self._network_proxy.url, "bypass": "<-loopback>"},
                )
            except BaseException:
                await self._release()
                raise
            self._context.set_default_timeout(self.timeout_ms)
            await self._install_url_guard()
            self._context.on("page", self._on_new_page)
        pages = self._context.pages
        if pages:
            self._show(pages[0])
        else:
            self._show(await self._context.new_page())

    def _show(self, page: Any) -> None:
        """Make ``page`` the one that is driven and shown."""
        self._page = page
        if page not in self._watched:
            self._watched.append(page)
            page.set_default_timeout(self.timeout_ms)
            page.on("download", self._on_download)
            page.on("dialog", self._on_dialog)
            page.on("close", self._on_page_closed)

    def _on_new_page(self, page: Any) -> None:
        """A page opened a window, as "Sign in with ..." does: it is in front until it closes."""
        self._show(page)
        if len(self._watched) > MAX_WINDOWS:
            spawn(self._watched[0].close(), "closing the oldest browser window")

    def _on_page_closed(self, page: Any) -> None:
        self._watched = [p for p in self._watched if p is not page]
        if self._page is page and self._watched:
            self._page = self._watched[-1]

    async def _on_dialog(self, dialog: Any) -> None:
        # nobody can press a message box here: a question is answered with no, as before
        if dialog.type != "beforeunload" and dialog.message:
            self._dialogs = [*self._dialogs[-4:], unseen.clean(str(dialog.message))[:500]]
        try:
            await (dialog.accept() if dialog.type == "beforeunload" else dialog.dismiss())
        except Exception as exc:  # noqa: BLE001 - it went with its page
            logger.debug("browser dialog: {}", type(exc).__name__)

    def take_dialogs(self) -> list[str]:
        said, self._dialogs = self._dialogs, []
        return said

    async def _prepare_window(self) -> dict[str, str | float | bool] | None:
        """Lock the profile and start the screen a window needs; the browser's environment."""
        if self.headless:
            return None
        await self._profile_lock.acquire()
        await asyncio.to_thread(_keep_nothing_typed, self.profile_dir)
        if virtual_display.has_screen():
            return None
        self._display = virtual_display.VirtualDisplay()
        await self._display.start()
        return dict(self._display.env)

    async def _release(self) -> None:
        """Give back what ran beside the browser."""
        await self._network_proxy.close()
        display, self._display = self._display, None
        if display is not None:
            await display.stop()
        self._profile_lock.release()

    def _on_download(self, download: Any) -> None:
        async def save() -> None:
            try:
                self.downloads_dir.mkdir(parents=True, exist_ok=True)
                name = Path(download.suggested_filename or "download").name or "download"
                if unseen.anything() and (
                    unseen.holds(name) or await asyncio.to_thread(_tells, await download.path())
                ):
                    logger.warning("browser: a download held a filled-in login and was not kept")
                    await download.delete()
                    return
                if apart.on():
                    # the browser's helper would follow a link that a command left there
                    kept = Path(await download.path())
                    target = self.downloads_dir / name
                    root = self.downloads_dir.parent
                    await asyncio.to_thread(copy_inside, kept, root, target)
                else:
                    await download.save_as(str(self.downloads_dir / name))
                logger.info("browser: downloaded {} into the workspace", name)
            except Exception as exc:  # noqa: BLE001
                logger.warning("browser: download failed: {}", exc)

        spawn(save(), "saving a browser download")

    async def set_url_guard(self, guard: Callable[[str], Awaitable[bool]]) -> None:
        self._url_guard = guard
        await self._install_url_guard()

    async def _install_url_guard(self) -> None:
        guard = self._url_guard
        if self._context is None or guard is None or self._guard_installed:
            return

        async def check(route: Any) -> None:
            url = str(route.request.url)
            if not self._may_go(route.request):
                await route.abort("blockedbyclient")
                return
            if await guard(url):
                await route.continue_()
                return
            self._blocked_url = url
            await route.abort("blockedbyclient")

        await self._context.route("**/*", check)
        self._guard_installed = True

    def _may_go(self, request: Any) -> bool:
        """Nothing goes to another site while a login is filled in, and what was filled in
        does not go to one afterwards either."""
        parts = urlparse(str(request.url))
        host = parts.hostname or ""
        if parts.scheme not in ("http", "https"):
            return True
        only = self._network_proxy.only
        if only is not None and not only(host):
            self._network_proxy.kept_from = host
            return False
        if not unseen.anything():
            return True
        body = (request.post_data_buffer or b"").decode("utf-8", "replace")
        return unseen.may_go(host, str(request.url), body, *request.headers.values())

    @asynccontextmanager
    async def only(self, at_home: Callable[[str], bool]) -> AsyncIterator[None]:
        proxy = self._network_proxy
        proxy.keep_to(at_home)
        try:
            yield
        finally:
            proxy.only = None

    @property
    def kept_from(self) -> str:
        """The last host that was out of reach while a login was filled in."""
        return self._network_proxy.kept_from

    async def goto(self, url: str) -> None:
        self._blocked_url = ""
        self._network_proxy.blocked_target = ""
        try:
            await self._page.goto(url, wait_until="domcontentloaded")
        except Exception as exc:
            blocked = self._blocked_url or self._network_proxy.blocked_target
            if blocked:
                self._blocked_url = ""
                self._network_proxy.blocked_target = ""
                raise PermissionError(
                    f"refusing to navigate to a private or local address: {blocked}"
                ) from exc
            raise

    async def evaluate(self, js: str, arg: Any = None) -> Any:
        return await self._page.evaluate(js, arg)

    async def click_at(self, x: float, y: float) -> None:
        await self._page.mouse.click(x, y)

    async def type_text(self, text: str) -> None:
        await self._page.keyboard.type(text, delay=20)

    async def press(self, key: str) -> None:
        await self._page.keyboard.press(key)

    async def scroll(self, dy: float) -> None:
        await self._page.mouse.wheel(0, dy)
        await self._page.wait_for_timeout(300)

    async def back(self) -> None:
        page = self._page
        before = page.url
        if await page.go_back(wait_until="domcontentloaded") is None:
            # nothing before it: a window another page opened closes
            if len(self._watched) > 1 and page.url == before:
                await page.close()

    # ------------------------------------------------------------------ the page as controls
    async def evaluate_frames(self, js: str, arg: Any = None) -> list[tuple[str, Any]]:
        page = self._page
        results: list[tuple[str, Any]] = [("", await page.evaluate(js, arg))]

        async def one(frame: Any) -> tuple[str, Any] | None:
            element = await frame.frame_element()
            ref = await element.evaluate(browser_page.NUMBER_JS)
            return (ref, await frame.evaluate(js, arg)) if ref else None

        # level by level: a frame has a place only once the page around it was read
        level = [page.main_frame]
        for _ in range(4):
            level = [child for frame in level for child in frame.child_frames][:20]
            if not level:
                break
            # a frame that hangs or goes away must not keep the page from being read
            answers = await asyncio.gather(
                *(asyncio.wait_for(one(f), 3) for f in level), return_exceptions=True
            )
            results += [a for a in answers if isinstance(a, tuple)]
        return results

    async def _frame_of(self, doc: str) -> Any:
        for frame in self._page.frames:
            try:
                if await asyncio.wait_for(frame.evaluate(browser_page.DOC_JS), 3) == doc:
                    return frame
            except Exception as exc:  # noqa: BLE001 - a frame on its way out
                logger.debug("browser frame: {}", type(exc).__name__)
        return None

    async def evaluate_doc(self, doc: str, js: str, arg: Any = None) -> Any:
        frame = await self._frame_of(doc)
        return await frame.evaluate(js, arg) if frame is not None else None

    async def click_doc(self, doc: str, arg: dict[str, Any]) -> bool:
        frame = await self._frame_of(doc)
        if frame is None:
            return False
        element = (await frame.evaluate_handle(browser_page.PICK_JS, arg)).as_element()
        if element is None:
            return False
        try:
            await element.click(timeout=3000)
        except Exception as exc:  # noqa: BLE001 - covered or moving: press it without a pointer
            logger.debug("browser click: {}", type(exc).__name__)
            return bool(await frame.evaluate(browser_page.PRESS_JS, arg))
        return True

    # ------------------------------------------------------------------ sign-ins
    async def cookie_hosts(self) -> list[str] | None:
        return [str(c.get("domain") or "") for c in await self._context.cookies()]

    async def forget_site(self, site: str) -> None:
        def ours(host: str) -> bool:
            host = host.strip(".").lower()
            return host == site or host.endswith("." + site)

        hosts = {h.strip(".") for h in await self.cookie_hosts() or [] if ours(h)}
        await self._context.clear_cookies(
            domain=re.compile(r"^\.?([^.]+\.)*" + re.escape(site) + "$", re.IGNORECASE)
        )
        page = await self._context.new_cdp_session(self._page)
        try:
            for host in hosts | {site, f"www.{site}"}:
                for scheme in ("https", "http"):
                    await page.send(
                        "Storage.clearDataForOrigin",
                        {"origin": f"{scheme}://{host}", "storageTypes": "all"},
                    )
        finally:
            await page.detach()
        for open_page in list(self._watched):
            if ours(urlparse(open_page.url).hostname or ""):
                await open_page.goto("about:blank")

    async def screenshot(self, quality: int = 55) -> bytes:
        return await self._page.screenshot(type="jpeg", quality=quality, scale="css")

    async def screenshot_covered(self, quality: int = 55) -> bytes:
        return await self._page.screenshot(
            type="jpeg", quality=quality, scale="css", mask=self._typed_fields(), mask_color="#777"
        )

    def _typed_fields(self) -> list[Any]:
        """The fields to cover, in every frame of the page."""
        return [f.locator(browser_page.FILLED) for f in self._page.frames if not f.is_detached()]

    async def url(self) -> str:
        return str(self._page.url)

    async def title(self) -> str:
        return str(await self._page.title())

    async def settle(self, timeout_ms: int) -> None:
        try:
            await self._page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
        except Exception as exc:  # noqa: BLE001
            # a slow page is still worth reading; a note in the log says why the read was early
            logger.debug("browser: page not settled after {} ms: {}", timeout_ms, exc)
        await self._page.wait_for_timeout(400)

    async def fetch(
        self,
        url: str,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        body: str | None = None,
    ) -> dict[str, Any]:
        await self.ensure()
        # the context's request API shares its cookie jar: a signed-in request
        # redirects come back to the caller, which checks where they point before following
        resp = await self._context.request.fetch(
            url, method=method.upper(), headers=headers or None, data=body, max_redirects=0
        )
        text = await resp.text()
        return {"status": resp.status, "headers": dict(resp.headers), "body": text, "url": resp.url}

    async def set_profile(self, profile: BrowserProfile) -> None:
        """A new user agent needs a new context; the profile directory (the logins) stays."""
        if profile == self.profile:
            return
        self.profile = profile
        if self._context is not None:
            url = await self.url() if self.open else ""
            await self._context.close()
            self._context = self._page = None
            self._watched = []
            self._guard_installed = False
            await self._release()
            await self.ensure()
            if url and url != "about:blank":
                await self.goto(url)

    async def close(self) -> None:
        try:
            if self._context is not None:
                try:
                    await self._context.close()
                except Exception as exc:  # noqa: BLE001
                    logger.debug("browser context cleanup: {}", exc)
            if self._pw is not None:
                try:
                    await self._pw.stop()
                except Exception as exc:  # noqa: BLE001
                    logger.debug("playwright cleanup: {}", exc)
        finally:
            self._context = self._page = self._pw = None
            self._watched = []
            self._guard_installed = False
            await self._release()


# ---------------------------------------------------------------------- the phone's WebView
class DeviceBackend(BrowserBackend):
    """The app's offscreen WebView on the phone, over the phone link.

    Requests (``op`` and its params) and what comes back — the protocol the Android app
    implements in ``DeviceBrowser.kt``::

        open      {}                              → {url, title}
        navigate  {url}                           → {url, title}
        evaluate  {js, arg}                       → {value}          runs (js)(arg), JSON result
        tap       {x, y}                          → {}               CSS px of the viewport
        type      {text}                          → {}               into the focused element
        key       {key}                           → {}               "Enter", "Tab", "Backspace" …
        scroll    {dy}                            → {}
        back      {}                              → {url, title}
        screenshot {quality}                      → {jpeg: base64, width, height}
        state     {}                              → {url, title, width, height}
        fetch     {url, method, headers, body}    → {status, headers, body, url}   with the WebView's cookies
        profile   {user_agent, width, height, mobile} → {}
        close     {}                              → {}
    """

    kind = "device"

    def __init__(
        self, link: PhoneLink, timeout_s: float = 30.0, profile: BrowserProfile | None = None
    ):
        self.link = link
        self.timeout_s = timeout_s
        # the phone's own WebView is mobile by nature; "" leaves its user agent alone
        self.profile = profile or replace(PROFILES["mobile"], user_agent="")
        self._open = False
        self._size: tuple[int, int] | None = None
        self._device: Any = None  # the phone the page was opened on

    @property
    def open(self) -> bool:
        # a phone that reconnected (app restarted) comes back with no page: open again
        device = self.link.browser_device
        return self._open and device is not None and device is self._device

    async def _req(self, op: str, **params: Any) -> dict[str, Any]:
        return await self.link.browser(op, params, timeout=self.timeout_s)

    async def ensure(self) -> None:
        if self.open:
            return
        result = await self._req(
            "open",
            user_agent=self.profile.user_agent,
            width=self.profile.width,
            height=self.profile.height,
            mobile=self.profile.mobile,
        )
        self._open = True
        self._device = self.link.browser_device
        if result.get("width") and result.get("height"):
            self._size = (int(result["width"]), int(result["height"]))

    async def goto(self, url: str) -> None:
        await self._req("navigate", url=url)

    async def evaluate(self, js: str, arg: Any = None) -> Any:
        result = await self._req("evaluate", js=js, arg=arg)
        value = result.get("value")
        if isinstance(value, str) and result.get("encoded") == "json":
            try:
                return json.loads(value)
            except ValueError:
                return value
        return value

    async def click_at(self, x: float, y: float) -> None:
        await self._req("tap", x=x, y=y)

    async def type_text(self, text: str) -> None:
        await self._req("type", text=text)

    async def press(self, key: str) -> None:
        await self._req("key", key=key)

    async def scroll(self, dy: float) -> None:
        await self._req("scroll", dy=dy)

    async def back(self) -> None:
        await self._req("back")

    async def screenshot(self, quality: int = 55) -> bytes:
        result = await self._req("screenshot", quality=quality)
        data = result.get("jpeg") or ""
        return base64.b64decode(data) if data else b""

    async def url(self) -> str:
        return str((await self._req("state")).get("url") or "")

    async def title(self) -> str:
        return str((await self._req("state")).get("title") or "")

    async def settle(self, timeout_ms: int) -> None:
        # the phone waits for its own page-finished callback inside navigate/tap; a short
        # pause covers scripts that navigate after the fact
        await self._req("settle", timeout_ms=min(timeout_ms, 8_000))

    async def fetch(
        self,
        url: str,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        body: str | None = None,
    ) -> dict[str, Any]:
        await self.ensure()
        result = await self._req(
            "fetch", url=url, method=method.upper(), headers=headers or {}, body=body
        )
        return {
            "status": int(result.get("status") or 0),
            "headers": dict(result.get("headers") or {}),
            "body": str(result.get("body") or ""),
            "url": str(result.get("url") or url),
        }

    async def set_profile(self, profile: BrowserProfile) -> None:
        self.profile = profile
        if self.open:
            await self._req(
                "profile",
                user_agent=profile.user_agent,
                width=profile.width,
                height=profile.height,
                mobile=profile.mobile,
            )

    async def close(self) -> None:
        if self._open:
            try:
                await self._req("close")
            except Exception as exc:  # noqa: BLE001
                logger.debug("device browser close: {}", exc)
        self._open = False


__all__ = [
    "DESKTOP_UA",
    "MOBILE_UA",
    "PROFILES",
    "BrowserBackend",
    "BrowserProfile",
    "DeviceBackend",
    "PlaywrightBackend",
    "profile_named",
]
