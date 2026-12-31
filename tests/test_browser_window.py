"""The browser with a window: the virtual screen, the profile's lock, the setting. What needs
Xvfb or Chromium is skipped where they are missing."""

from __future__ import annotations

import asyncio
import os
import socket
import sqlite3
import sys
from pathlib import Path

import pytest

from nanomuse.config import load_settings
from nanomuse.tools import virtual_display
from nanomuse.tools.browser_backends import (
    DESKTOP_UA,
    MOBILE_UA,
    PROFILES,
    PlaywrightBackend,
    _ProfileLock,
)
from nanomuse.tools.virtual_display import VirtualDisplay

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")
xvfb = pytest.mark.skipif(not virtual_display.available(), reason="Xvfb is not installed")


def test_the_environment_wins_over_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    file = tmp_path / "config.toml"
    file.write_text("[browser]\nheadless = true\n")
    monkeypatch.delenv("NANOMUSE_BROWSER_HEADLESS", raising=False)
    assert load_settings(file).browser.headless
    monkeypatch.setenv("NANOMUSE_BROWSER_HEADLESS", "0")
    assert not load_settings(file).browser.headless
    file.write_text("[browser]\nheadless = false\n")
    monkeypatch.setenv("NANOMUSE_BROWSER_HEADLESS", "1")
    assert load_settings(file).browser.headless


def test_a_window_says_what_it_is(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(virtual_display, "has_screen", lambda: True)
    window = PlaywrightBackend(tmp_path, headless=False)
    assert window.user_agent == ""
    window.profile = PROFILES["mobile"]
    assert window.user_agent == MOBILE_UA
    assert PlaywrightBackend(tmp_path).user_agent == DESKTOP_UA


def test_without_any_screen_the_browser_is_headless(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(virtual_display, "has_screen", lambda: False)
    monkeypatch.setattr(virtual_display, "available", lambda: False)
    assert PlaywrightBackend(tmp_path, headless=False).headless
    monkeypatch.setattr(virtual_display, "available", lambda: True)
    assert not PlaywrightBackend(tmp_path, headless=False).headless


@linux
def test_a_desktop_counts_as_a_screen():
    assert virtual_display.has_screen({"DISPLAY": ":0"})
    assert virtual_display.has_screen({"WAYLAND_DISPLAY": "wayland-0"})
    assert not virtual_display.has_screen({})


@linux
async def test_the_profile_lock_clears_only_what_another_machine_left(tmp_path: Path):
    def mark(host: str) -> None:
        for name in _ProfileLock.MARKS:
            (tmp_path / name).unlink(missing_ok=True)
            os.symlink(f"{host}-77", tmp_path / name)

    first, second = _ProfileLock(tmp_path), _ProfileLock(tmp_path)
    mark("replaced-container")
    await first.acquire()
    assert not any((tmp_path / name).is_symlink() for name in _ProfileLock.MARKS)

    # in use: the other one gets a sentence and leaves the marks alone
    mark("replaced-container")
    with pytest.raises(RuntimeError, match="in use"):
        await second.acquire(wait_s=0.1)
    assert (tmp_path / "SingletonLock").is_symlink()

    first.release()
    mark(socket.gethostname())
    await second.acquire(wait_s=0.1)
    assert (tmp_path / "SingletonLock").is_symlink()
    second.release()


@linux
@xvfb
async def test_the_virtual_screen_admits_only_its_key_and_leaves_nothing():
    display = VirtualDisplay()
    await display.start()
    try:
        number = int(display.env["DISPLAY"][1:])
        authority = Path(display.env["XAUTHORITY"])
        assert display.running and authority.stat().st_mode & 0o077 == 0
        with pytest.raises(RuntimeError, match="refused"):
            virtual_display._connect(number, b"\0" * 16).close()
    finally:
        await display.stop()
    assert not display.running and not authority.parent.exists()


@linux
@xvfb
async def test_a_sign_in_survives_the_change_between_headless_and_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("Chromium is not installed")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    cookie = {"name": "session", "value": "1", "url": "https://shop.example", "expires": 4e9}
    for run, headless in enumerate((True, False, True)):
        backend = PlaywrightBackend(tmp_path / "profile", headless=headless, locale="de-DE")
        await backend.ensure()
        try:
            kept = await backend._context.cookies("https://shop.example")
            assert [c["name"] for c in kept] == (["session"] if run else [])
            assert await backend.evaluate("() => navigator.language") == "de-DE"
            assert await backend.evaluate("() => navigator.webdriver") is True
            assert (await backend.screenshot())[:2] == b"\xff\xd8"
            await backend._context.add_cookies([cookie])
        finally:
            await backend.close()
        assert backend._display is None


@linux
@xvfb
async def test_the_browser_with_a_window_keeps_nothing_that_was_typed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("Chromium is not installed")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    preferences = tmp_path / "Default" / "Preferences"
    preferences.parent.mkdir()
    preferences.write_text('{"profile": {"name": "kept"}}')
    backend = PlaywrightBackend(tmp_path, headless=False)
    await backend.ensure()
    try:

        async def answer(route) -> None:
            await route.fulfill(
                body="<form action=/next><input name=code><input type=password name=pw><button>Go</button></form>",
                content_type="text/html",
            )

        await backend._context.route("**/*", answer)
        await backend.goto("https://shop.example/")
        for field in ("code", "pw"):
            await backend.evaluate("(n) => document.querySelector(`[name=${n}]`).focus()", field)
            await backend.type_text(f"typed-{field}-4711")
        await backend.press("Enter")
        await backend.settle(5000)
        # a second page makes the browser finish with the first
        await backend.goto("https://shop.example/")
        await asyncio.sleep(1)
    finally:
        await backend.close()
    assert "kept" in preferences.read_text()
    store = sqlite3.connect(tmp_path / "Default" / "Web Data")
    assert store.execute("select name, value from autofill").fetchall() == []
    store.close()
