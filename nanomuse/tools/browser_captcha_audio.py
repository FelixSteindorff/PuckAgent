"""The version of a captcha to listen to, for the person who has the page (docs/browser.md,
"Listening to a captcha").

The browser runs on the server, so its sound does not reach anybody. reCAPTCHA hands its
recording out as a file; the page that shows it loads it here with its own session, and it is
passed on to the person. They listen and type what they hear. No model and no speech
recognition gets the recording, and we write it nowhere: not to a file, the log or the audit.

This fetches nothing but that file: the address comes from the captcha's own frame, and it has
to be the recording's path on one of the provider's two hosts, the one the frame itself is on.
"""

from __future__ import annotations

import base64
import binascii
from typing import Any, Literal, TypedDict
from urllib.parse import urlsplit

from nanomuse.tools import browser_captcha
from nanomuse.tools.browser_captcha import Found, _quick, find, find_soon, passed, press_box

HOSTS = frozenset({"www.google.com", "www.recaptcha.net"})
#: a recording is a few seconds long and well under this
MAX_BYTES = 1_000_000
MAX_SECONDS = 60.0
#: how long a new recording is waited for
WAIT_S = 8.0

_AUDIO_BUTTON = "#recaptcha-audio-button"
_ANOTHER = "#recaptcha-reload-button"
_ENTRY = "#audio-response"
_VERIFY = "#recaptcha-verify-button"

# the address of the recording while its field is there to be filled
_SOURCE_JS = r"""() => {
  const entry = document.querySelector('#audio-response');
  if (!entry || !entry.getClientRects().length) return '';
  const sound = document.querySelector('#audio-source');
  const link = document.querySelector('a.rc-audiochallenge-tdownload-link');
  return (sound && sound.src) || (link && link.href) || '';
}"""
# loaded by the page itself: its cookies, its way out to the network, no redirect elsewhere
_LOAD_JS = r"""async ({url, max}) => {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), 10000);
  try {
    const answer = await fetch(url, {redirect: 'error', credentials: 'same-origin', signal: stop.signal});
    if (!answer.ok || !answer.body) return '';
    const parts = [];
    let size = 0;
    for (const reader = answer.body.getReader();;) {
      const {done, value} = await reader.read();
      if (done) break;
      size += value.length;
      if (size > max) { stop.abort(); return ''; }
      parts.push(value);
    }
    let text = '';
    for (const part of parts) for (let i = 0; i < part.length; i += 8192) text += String.fromCharCode(...part.subarray(i, i + 8192));
    return btoa(text);
  } catch { return ''; } finally { clearTimeout(timer); }
}"""

State = Literal["ready", "solved", "again", "none", "no_audio", "refused", "gone", "failed"]


class Heard(TypedDict):
    """``ready`` comes with the recording (MP3, base64). ``again``: the answer was not enough,
    there is a new recording. ``refused``: the provider gives this browser none. ``gone``: the
    captcha closed or ran out meanwhile."""

    outcome: State
    sound: str


def _state(outcome: State, sound: str = "") -> Heard:
    return {"outcome": outcome, "sound": sound}


def can_listen(found: Found) -> bool:
    """hCaptcha and Turnstile have no recording; that of a page's own captcha is not fetched."""
    return found.provider == "reCAPTCHA"


def is_recording(url: str, frame_url: str) -> bool:
    try:
        at, frame = urlsplit(url), urlsplit(frame_url)
    except ValueError:
        return False
    return (
        at.scheme == "https"
        and at.netloc in HOSTS  # as a whole: no port, no user name
        and at.netloc == frame.netloc
        and at.path.startswith(("/recaptcha/api2/payload", "/recaptcha/enterprise/payload"))
        and ".." not in at.path
    )


_RATES_1 = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
_RATES_2 = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)


def mp3_seconds(data: bytes) -> float:
    """How long an MP3 plays, counted frame by frame; 0 for anything that is none."""
    at = 0
    if data[:3] == b"ID3" and len(data) >= 10:
        at = 10 + (data[6] << 21 | data[7] << 14 | data[8] << 7 | data[9])
    seconds = 0.0
    while at + 4 <= len(data):
        head = int.from_bytes(data[at : at + 4], "big")
        version, layer = head >> 19 & 3, head >> 17 & 3
        rate, hertz = head >> 12 & 15, head >> 10 & 3
        if head >> 21 != 0x7FF or version == 1 or layer != 1 or rate in (0, 15) or hertz == 3:
            break  # a tag at the end, or no MP3
        first = version == 3
        sampling = (44100, 48000, 32000)[hertz] // {3: 1, 2: 2, 0: 4}[version]
        bits = (_RATES_1 if first else _RATES_2)[rate] * 1000
        at += (144 if first else 72) * bits // sampling + (head >> 9 & 1)
        seconds += (1152 if first else 576) / sampling
    return seconds


async def _source(found: Found) -> str:
    return str(await _quick(found.frame.evaluate(_SOURCE_JS), "") or "")


async def _load(found: Found, url: str) -> str:
    """The recording as base64, or nothing when it is not one."""
    if not is_recording(url, found.frame.url):
        return ""
    sound = await found.frame.evaluate(_LOAD_JS, {"url": url, "max": MAX_BYTES})
    try:
        data = base64.b64decode(sound, validate=True)
    except (binascii.Error, TypeError, ValueError):
        return ""
    return sound if len(data) <= MAX_BYTES and 0 < mp3_seconds(data) <= MAX_SECONDS else ""


async def listen(page: Any, *, another: bool = False) -> Heard:
    """Open the version to listen to, or ask for ``another`` recording, and fetch it."""
    found = await find_soon(page)
    if found is None:
        return _state("none")
    if not can_listen(found):
        return _state("no_audio")
    if await passed(page):
        return _state("solved")
    if found.task is None:
        state = await press_box(page, found)
        if state == "solved":
            return _state("solved")
        found = await find(page) or found
    if found.blocked:
        return _state("refused")
    if found.task is None:
        return _state("failed")
    before = await _source(found)
    if another or not before:
        button = found.frame.locator(_ANOTHER if before else _AUDIO_BUTTON).first
        if not await button.count():
            return _state("no_audio")
        await button.click(timeout=3000)
    url = "" if another else before
    for _ in range(int(WAIT_S / 0.5)):
        if url and url != (before if another else ""):
            break
        await page.wait_for_timeout(500)
        now = await find(page)
        if now is None or now.task is None:
            return _state("solved" if await passed(page) else "gone")
        if now.blocked:
            return _state("refused")
        found = now
        url = await _source(found)
    sound = await _load(found, url) if url else ""
    return _state("ready", sound) if sound else _state("failed")


async def answer(page: Any, text: str) -> Heard:
    """Type what the person heard into the captcha's field and press its button."""
    if await passed(page):
        return _state("solved")
    found = await find(page)
    if found is None or found.task is None:
        return _state("gone")
    if found.blocked:
        return _state("refused")
    before = await _source(found)
    if not before:
        return _state("gone")
    try:
        await found.frame.locator(_ENTRY).first.fill(text, timeout=3000)
        await found.frame.locator(_VERIFY).first.click(timeout=3000)
    except Exception:  # noqa: BLE001 - its words could quote what was typed
        return _state("failed")
    for _ in range(int(browser_captcha.ANSWER_S / 0.5)):
        await page.wait_for_timeout(500)
        if await passed(page):
            return _state("solved")
        now = await find(page)
        if now is None:
            return _state("solved")  # the page went on
        if now.blocked:
            return _state("refused")
        if now.task is None:
            continue  # it closes before it says that it was right
        source = await _source(now)
        if source and source != before:
            return _state("again")
    now = await find(page)
    return _state("again" if now is not None and now.task is not None else "gone")


__all__ = ["HOSTS", "Heard", "answer", "can_listen", "is_recording", "listen", "mp3_seconds"]
