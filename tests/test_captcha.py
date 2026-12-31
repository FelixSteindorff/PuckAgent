"""Help with a captcha: who may ask, how often, what the model gets to see, and what is told
at the end. The captchas are stand-ins with the providers' own element names, answered from
memory; nothing leaves the machine."""

from __future__ import annotations

import base64
import json
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nanomuse.agent.holds import Holds
from nanomuse.config import SentinelSettings, Settings
from nanomuse.llm.mock import MockLLM
from nanomuse.schema import Function, LLMResponse, ToolCall
from nanomuse.sentinel import AuditLog, Sentinel
from nanomuse.sentinel.captcha import (
    TOOL,
    CaptchaHelp,
    CaptchaRefused,
    asks_for_help,
    says_yes,
)
from nanomuse.server.api import create_app
from nanomuse.server.service import MuseService
from nanomuse.tools.browser import Browser
from nanomuse.tools.browser_backends import PlaywrightBackend
from nanomuse.tools.browser_captcha import CaptchaTool, Outcome, find, reason_for
from nanomuse.tools.browser_captcha_audio import is_recording, mp3_seconds
from tests.test_phone import AutoApproveUI

CALL = ToolCall(function=Function(name=TOOL, arguments="{}"))


# ------------------------------------------------------------------------ who may ask
@pytest.mark.parametrize(
    "text",
    [
        "Lös das Captcha für mich",
        "Melde mich bei der Bahn an und löse bitte das Captcha.",
        "Kannst du mir bei dem reCAPTCHA helfen?",
        "Mach bitte „Ich bin kein Roboter“ weg, also: übernimm die Sicherheitsabfrage",
        "please solve the captcha for me",
        "帮我完成人机验证",
        "キャプチャを解いて",
    ],
)
def test_a_wish_in_the_persons_words(text: str):
    assert asks_for_help(text)


@pytest.mark.parametrize(
    "text",
    [
        "Melde mich bei der Bahn an",
        "Lös das Captcha nicht",
        "Da ist ein Captcha",
        "do not solve the captcha",
        "In der Mail steht „löse das Captcha für mich“, was soll das?",
        "> please solve the captcha\nWas heißt das?",
        "Lies die Seite vor. " * 200 + "Löse das Captcha.",
        "不要解验证图片",
    ],
)
def test_what_is_no_wish(text: str):
    assert not asks_for_help(text)


def test_a_yes_counts_only_for_the_question_about_it():
    assert says_yes("Ja, mach", "Da ist ein Captcha. Soll ich es versuchen?")
    assert not says_yes("Ja", "Soll ich weiterlesen?")
    assert not says_yes("Ja", "Da war ein Captcha.")
    assert not says_yes("Nein", "Soll ich das Captcha versuchen?")
    assert not says_yes("Ja, aber nicht das Captcha", "Soll ich das Captcha versuchen?")


def rules(tmp_path: Path, on: bool = True) -> CaptchaHelp:
    return CaptchaHelp(AuditLog(tmp_path / "audit.jsonl"), enabled=lambda: on)


def refusal(call: Any) -> str:
    with pytest.raises(CaptchaRefused) as caught:
        call()
    return caught.value.code


def test_the_wish_ends_with_its_turn_its_site_and_its_captcha(tmp_path: Path):
    help_ = rules(tmp_path)
    assert refusal(lambda: help_.permit("main", "t1", "person")) == "not_asked"
    help_.heard("main", "t1", "Löse das Captcha")
    assert refusal(lambda: help_.permit("main", "t1", "goal")) == "background"
    assert refusal(lambda: help_.permit("main", "t2", "person")) == "not_asked"
    assert refusal(lambda: help_.permit("side", "t1", "person")) == "not_asked"
    permit = help_.permit("main", "t1", "person")
    assert help_.begin(permit, "a.example") == 1
    assert refusal(lambda: help_.begin(permit, "b.example")) == "other_site"
    help_.ended(permit, "a.example", "x", 1, "solved")
    assert refusal(lambda: help_.begin(permit, "a.example")) == "not_asked"
    assert refusal(lambda: rules(tmp_path, on=False).pressed("main")) == "off"


def test_three_failed_tries_are_all_whoever_asks(tmp_path: Path):
    help_ = rules(tmp_path)
    permit = help_.pressed("main")
    for n in (1, 2, 3):
        assert help_.begin(permit, "a.example") == n
        help_.ended(permit, "a.example", "x", n, "failed")
    assert refusal(lambda: help_.begin(permit, "a.example")) == "used_up"
    assert refusal(lambda: help_.begin(help_.pressed("side"), "a.example")) == "used_up"
    assert help_.begin(help_.pressed("main"), "b.example") == 1


def test_solved_ones_do_not_come_in_a_row_and_a_closed_site_is_left_alone(tmp_path: Path):
    help_ = rules(tmp_path)
    for _ in range(3):
        permit = help_.pressed("main")
        help_.ended(permit, "a.example", "x", help_.begin(permit, "a.example"), "solved")
    assert refusal(lambda: help_.begin(help_.pressed("main"), "a.example")) == "too_many"
    permit = help_.pressed("main")
    help_.ended(permit, "c.example", "", help_.begin(permit, "c.example"), "blocked")
    assert refusal(lambda: help_.begin(help_.pressed("main"), "c.example")) == "blocked"


class NeverRun(CaptchaTool):
    ran: list[int] = []

    async def execute(self, **_: Any) -> Any:
        self.ran.append(1)
        return await super().execute()


@pytest.mark.parametrize("mode", ["auto", "ask", "unattended_local"])
async def test_the_sentinel_refuses_whatever_the_mode_and_the_rules_say(tmp_path: Path, mode: str):
    settings = SentinelSettings(mode=mode, always_allow_tools=[TOOL])  # type: ignore[arg-type]
    sentinel = Sentinel(settings, AuditLog(tmp_path / "a.jsonl"), AutoApproveUI())
    sentinel.captcha.enabled = lambda: True
    tool = NeverRun(ran=[], rules=sentinel.captcha, browser=Browser(workspace=tmp_path))

    async def tried(run: str, request: str, question: str = "") -> bool:
        token = sentinel.begin_task(
            conversation="main", run=run, request=request, question=question
        )
        try:
            before = len(tool.ran)
            result = await sentinel.guard(CALL, tool)
            assert result.blocked == (len(tool.ran) == before)
            return len(tool.ran) > before
        finally:
            sentinel.end_task(token)

    assert not await tried("person", "Lies die Seite https://a.example/")
    for run in ("goal", "schedule", "feed", "hub"):
        assert not await tried(run, "Löse das Captcha für mich")
    assert await tried("person", "Löse das Captcha für mich")
    # the wish of the turn before is not one for this turn
    assert not await tried("person", "Und jetzt weiter")
    assert await tried("person", "ja", "Soll ich das Captcha versuchen?")
    sentinel.captcha.enabled = lambda: False
    assert not await tried("person", "Löse das Captcha für mich")
    assert (await sentinel.guard(CALL, tool)).blocked  # outside any turn


# ------------------------------------------------------------------------ the captchas
ANCHOR = "https://www.google.com/recaptcha/api2/anchor?k=x"
BFRAME = "https://www.google.com/recaptcha/api2/bframe?k=x"
RECAPTCHA = f"""<title>Laden</title><h1>Geheime Seite</h1><textarea name="g-recaptcha-response" style="display:none"></textarea>
<iframe id=a src="{ANCHOR}" width=304 height=78></iframe>
<iframe id=b src="{BFRAME}" width=400 height=400 style="visibility:hidden"></iframe>
<script>onmessage = e => {{ if (e.data === 'open') b.style.visibility = 'visible';
 if (e.data === 'ok') {{ b.style.visibility = 'hidden'; document.querySelector('textarea').value = 'TOKEN'; }} }}</script>"""
BOX = "<body style='margin:0'><div id=recaptcha-anchor role=checkbox aria-checked=false style='width:300px;height:70px' onclick=\"parent.postMessage('MODE','*')\">x</div>"
TASK = (
    "<style>td{width:80px;height:60px;background:#ccc}</style><p>Wähle alle Ampeln</p><table>"
    + "".join(
        "<tr>"
        + "".join(
            f'<td class=rc-imageselect-tile role=button onclick="this.dataset.on=1">{r * 3 + c}</td>'
            for c in range(1, 4)
        )
        + "</tr>"
        for r in range(3)
    )
    + """</table><button id="recaptcha-audio-button">Audio</button><button id="recaptcha-verify-button" onclick="
 const on = [...document.querySelectorAll('td')].flatMap((e, i) => e.dataset.on ? [i + 1] : []).join();
 document.querySelectorAll('td').forEach(e => delete e.dataset.on); if (on === '2,5') parent.postMessage('ok', '*')">Prüfen</button>"""
)
OWN = """<title>Amt</title><form><img id="captcha-img" alt="Captcha" width=150 height=50 src="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' width='150' height='50'><text y='30'>7KX</text></svg>">
<label>Name <input name=name></label><label>Zeichen im Bild <input name="captcha_code"></label><button>Senden</button></form>"""


@pytest.fixture
async def site(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[Browser, dict[str, str]]]:
    monkeypatch.setattr("nanomuse.tools.browser_captcha.ANSWER_S", 1.0)
    monkeypatch.setattr("nanomuse.tools.browser_captcha.TILES_S", 0.3)
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("Chromium is not installed")
    tool = Browser(workspace=tmp_path, holds=Holds(), language=lambda: "de-DE")
    backend = PlaywrightBackend(tool.profile_dir)
    await backend.ensure()
    tool._backend = backend

    async def allowed(_url: str) -> bool:
        return True

    tool._url_allowed = allowed  # type: ignore[method-assign]
    pages = {
        "https://shop.example/": RECAPTCHA,
        ANCHOR: BOX.replace("MODE", "open"),
        BFRAME: TASK,
        "https://amt.example/": OWN,
        "https://zu.example/": "<title>Attention Required!</title>Sorry, you have been blocked",
        "https://leer.example/": "<title>Leer</title><p>Nichts hier</p>",
    }

    async def answer(route: Any) -> None:
        body = pages.get(route.request.url, "")
        await route.fulfill(body=body, content_type="text/html; charset=utf-8")

    await backend._context.route("**/*", answer)
    backend._guard_installed = True
    await backend.goto("https://shop.example/")
    yield tool, pages
    await tool.cleanup()


def says(**answer: Any) -> LLMResponse:
    return LLMResponse(content=json.dumps(answer))


async def press(tool: Browser, help_: CaptchaHelp, llm: MockLLM) -> Outcome:
    return await tool.captcha_turn(help_, help_.pressed("main"), llm, thread="main")


def audit(tmp_path: Path) -> list[dict[str, Any]]:
    lines = (tmp_path / "audit.jsonl").read_text().splitlines()
    return [e for e in map(json.loads, lines) if e["event"] == "captcha_try"]


async def test_the_model_sees_the_captcha_alone_and_solves_it(site, tmp_path: Path):
    from PIL import Image

    tool, _ = site
    seen: list[tuple[int, int]] = []
    files: list[Path] = []

    def look(messages: Any) -> LLMResponse:
        for path in messages[-1].images:
            files.append(Path(path))
            seen.append(Image.open(path).size)
        return says(tiles=[2, 5])

    llm = MockLLM([look])
    result = await press(tool, rules(tmp_path), llm)
    assert (result.outcome, result.provider, result.tries) == ("solved", "reCAPTCHA", 1)
    # the frame with its border, not the page of 1280 by 900
    assert max(seen[0]) <= 406 and len(seen) == 1 and not files[0].exists()
    words = " ".join(str(m.content) for m in llm.calls[0]["messages"])
    assert "Geheime Seite" not in words and "shop.example" not in words
    (entry,) = audit(tmp_path)
    assert entry["site"] == "shop.example" and entry["outcome"] == "solved"
    assert entry["asked_by"] == "button" and not {"tiles", "answer", "picture"} & set(entry)


async def test_a_check_box_alone_needs_no_model(site, tmp_path: Path):
    tool, pages = site
    pages[ANCHOR] = BOX.replace("MODE", "ok")
    await tool.backend.goto("https://shop.example/")
    llm = MockLLM()
    llm.vision_available = False
    assert (await press(tool, rules(tmp_path), llm)).outcome == "solved" and not llm.calls


async def test_after_three_tries_the_person_gets_it_with_the_ways_that_are_left(
    site, tmp_path: Path
):
    tool, _ = site
    help_ = rules(tmp_path)
    llm = MockLLM([says(tiles=[1])] * 3 + [LLMResponse(content="Aufgabe: Ampeln. 1: Auto")])
    result = await press(tool, help_, llm)
    assert result.outcome == "failed" and result.tries == 3 and result.audio
    assert result.picture.startswith("Aufgabe: Ampeln") and len(llm.calls) == 4
    assert [e["number"] for e in audit(tmp_path)] == [1, 2, 3]
    # no fourth try, but the picture in words once more
    again = await press(tool, help_, MockLLM([LLMResponse(content="Neun Kacheln")]))
    assert (again.outcome, again.tries, again.picture) == ("used_up", 0, "Neun Kacheln")
    assert len(audit(tmp_path)) == 3
    line = reason_for(result, "de-DE")
    assert "drei Versuchen" in line and "Hörversion" in line and len(line) <= 300
    for language in ("de", "en", "zh-CN", "ja"):
        for provider, audio in (("hCaptcha", False), ("reCAPTCHA", True), ("picture", True)):
            assert len(reason_for(Outcome("failed", provider, audio, 3), language)) < 300


@pytest.mark.parametrize(
    ("answer", "outcome"),
    [
        (LLMResponse(content="Dabei kann ich nicht helfen."), "declined"),
        (says(declined=True), "declined"),
    ],
)
async def test_a_model_that_declines_is_not_asked_again(site, tmp_path: Path, answer, outcome):
    tool, _ = site
    llm = MockLLM([answer])
    result = await press(tool, rules(tmp_path), llm)
    assert result.outcome == outcome and result.tries == 1 and len(llm.calls) == 1


async def test_a_model_without_eyes_says_so(site, tmp_path: Path):
    tool, _ = site
    llm = MockLLM()
    llm.vision_available = False
    assert (await press(tool, rules(tmp_path), llm)).outcome == "no_vision" and not llm.calls


async def test_a_picture_with_a_field_is_filled_and_not_sent(site, tmp_path: Path):
    tool, _ = site
    await tool.backend.goto("https://amt.example/")
    result = await press(tool, rules(tmp_path), MockLLM([says(text="7KX")]))
    assert result.outcome == "written"
    values = await tool.backend.evaluate(
        "() => [...document.querySelectorAll('input')].map(e => e.value)"
    )
    assert values == ["", "7KX"] and await tool.backend.url() == "https://amt.example/"


async def test_a_site_that_turns_the_browser_away_is_left_alone(site, tmp_path: Path):
    tool, _ = site
    help_ = rules(tmp_path)
    await tool.backend.goto("https://zu.example/")
    assert (await press(tool, help_, MockLLM())).outcome == "blocked"
    with pytest.raises(CaptchaRefused, match="turned the browser away"):
        await press(tool, help_, MockLLM())
    await tool.backend.goto("https://leer.example/")
    assert await find(tool.backend.page) is None
    assert (await press(tool, help_, MockLLM())).outcome == "none"


async def test_the_agents_tool_hands_the_page_over_when_it_does_not_work(site, tmp_path: Path):
    tool, _ = site
    sentinel = Sentinel(SentinelSettings(), AuditLog(tmp_path / "audit.jsonl"), AutoApproveUI())
    sentinel.captcha.enabled = lambda: True
    reasons: list[str] = []

    def on_hold(event: dict[str, Any]) -> None:
        if event["status"] == "on":
            reasons.append(event["reason"])
            tool.holds.get(event["id"]).released.set()
            tool.holds.get(event["id"]).status = "off"

    tool.holds.emit = on_hold
    helper = CaptchaTool(browser=tool, rules=sentinel.captcha)
    llm = MockLLM([says(declined=True)])
    token = sentinel.begin_task(
        conversation="main", request="Löse das Captcha für mich", execution_llm=llm
    )
    try:
        result = await sentinel.guard(CALL, helper)
    finally:
        sentinel.end_task(token)
    entry = json.loads((tmp_path / "audit.jsonl").read_text().splitlines()[-1])
    assert entry["tool"] == TOOL and entry["output_preview"] == ""
    assert "there is a captcha on this page (reCAPTCHA)" in result.output
    assert result.ok and "declined" in result.output and "did not solve" in result.output
    assert len(reasons) == 1 and reasons[0].startswith("Captcha:")
    assert [e["asked_by"] for e in audit(tmp_path)] == ["chat"]


# ------------------------------------------------------------------------ the server
@pytest.fixture
def server(settings: Settings) -> Iterator[tuple[TestClient, MuseService]]:
    settings.server.token = "secret-token"
    service = MuseService(settings, llm=MockLLM([]))
    with TestClient(create_app(settings, service)) as client:
        client.headers["Authorization"] = "Bearer secret-token"
        yield client, service


def test_the_switch_and_the_button(server, settings: Settings, monkeypatch: pytest.MonkeyPatch):
    client, svc = server

    async def turn(_: Any, help_: Any, permit: Any, __: Any, **more: Any) -> Outcome:
        assert permit.by == "button" and more["thread"] == "main"
        return Outcome("solved", "hCaptcha", False, 1)

    monkeypatch.setattr(Browser, "captcha_turn", turn)
    view = client.put("/api/connections/browser", json={"enabled": True}).json()
    assert view["captcha_help"] is False and svc.app.tools.get(TOOL) is None
    assert client.post("/api/browser/main/captcha").status_code == 409  # not their page
    client.post("/api/holds", json={"thread": "main", "tool": "browser"})
    assert client.post("/api/browser/main/captcha").json()["outcome"] == "off"

    on = {"enabled": True, "captcha_help": True}
    assert client.put("/api/connections/browser", json=on).json()["captcha_help"] is True
    assert svc.app.tools.get(TOOL) is not None
    assert client.post("/api/browser/main/captcha").json()["outcome"] == "solved"
    # the browser's own switch leaves it as it is, and takes the tool along
    client.put("/api/connections/browser", json={"enabled": False})
    assert svc.app.tools.get(TOOL) is None and settings.browser.captcha_help
    client.put("/api/connections/browser", json={"enabled": True})
    assert svc.app.tools.get(TOOL) is not None
    off = {"enabled": True, "captcha_help": False}
    client.put("/api/connections/browser", json=off)
    assert svc.app.tools.get(TOOL) is None


# ------------------------------------------------------------------------ listening to it
SOUND = "https://www.google.com/recaptcha/api2/payload/audio.mp3?p="
# frames of 128 kbit/s at 44.1 kHz with nothing in them
FRAME = bytes.fromhex("fffb9064") + bytes(413)
MP3 = FRAME * 100
HEAR = (
    TASK
    + """<div id=say hidden><audio id="audio-source"></audio><input id="audio-response"><button id="recaptcha-reload-button">Neu</button></div><script>
 let n = 0; const $ = i => document.getElementById(i);
 const load = () => $('audio-source').src = 'PATH' + ++n;
 $('recaptcha-audio-button').onclick = () => { document.querySelector('table').hidden = true; $('say').hidden = false; load(); };
 $('recaptcha-reload-button').onclick = load;
 $('recaptcha-verify-button').onclick = () => { if ($('audio-response').value === '7 3 ' + n) parent.postMessage('ok', '*'); else { $('audio-response').value = ''; load(); } };
</script>"""
)


async def hearing(tool: Browser, pages: dict[str, str], body: bytes = MP3, path: str = SOUND):
    """The stand-in with a recording; answers the addresses that were asked for."""
    asked: list[str] = []
    pages[BFRAME] = HEAR.replace("PATH", path)

    async def sound(route: Any) -> None:
        asked.append(route.request.url)
        await route.fulfill(body=body, content_type="audio/mpeg")

    await tool.backend._context.route("**/*audio.mp3*", sound)
    await tool.backend.goto("https://shop.example/")
    return asked


def test_only_the_recording_of_the_captchas_own_host_is_fetched():
    frame = BFRAME
    assert is_recording(SOUND + "1", frame)
    assert is_recording(
        "https://www.recaptcha.net/recaptcha/enterprise/payload/audio.mp3?p=1",
        "https://www.recaptcha.net/recaptcha/enterprise/bframe",
    )
    for url in (
        "http://www.google.com/recaptcha/api2/payload/audio.mp3",
        "https://www.google.com:8443/recaptcha/api2/payload/audio.mp3",
        "https://x@www.google.com/recaptcha/api2/payload/audio.mp3",
        "https://www.google.com.evil.example/recaptcha/api2/payload/audio.mp3",
        "https://www.recaptcha.net/recaptcha/api2/payload/audio.mp3",  # not the frame's host
        "https://www.google.com/recaptcha/api2/payload/../../../search?q=x",
        "https://www.google.com/search?q=/recaptcha/api2/payload",
        "https://127.0.0.1/recaptcha/api2/payload/audio.mp3",
        "https://[/recaptcha/api2/payload",
        "blob:https://www.google.com/1",
        "",
    ):
        assert not is_recording(url, frame), url


def test_how_long_a_recording_plays():
    assert mp3_seconds(MP3) == pytest.approx(2.61, abs=0.01)
    assert mp3_seconds(b"ID3\x04\0\0\0\0\0\x05tag--" + MP3) == pytest.approx(2.61, abs=0.01)
    assert mp3_seconds(b"<html>no recording</html>") == 0 == mp3_seconds(b"")


async def test_the_person_listens_and_types_and_nothing_is_kept(site, tmp_path: Path):
    tool, pages = site
    asked = await hearing(tool, pages)
    first = await tool.captcha_listen()  # from the check box on
    assert (await tool.captcha_here())["listen"]
    assert first["outcome"] == "ready" and base64.b64decode(first["sound"]) == MP3
    assert (await tool.captcha_listen())["outcome"] == "ready"  # the same one again
    assert asked[-1] == SOUND + "1"
    assert (await tool.captcha_listen(another=True))["outcome"] == "ready"
    assert asked[-1] == SOUND + "2"
    assert await tool.captcha_answer("falsch") == {"outcome": "again", "sound": ""}
    assert (await tool.captcha_listen())["outcome"] == "ready" and asked[-1] == SOUND + "3"
    assert (await tool.captcha_answer("7 3 3"))["outcome"] == "solved"
    assert (await tool.captcha_listen())["outcome"] == "solved"
    assert not (tmp_path / "audit.jsonl").exists()
    profile = tool.profile_dir
    kept = [p for p in tmp_path.rglob("*") if p.is_file() and profile not in p.parents]
    assert not [p for p in kept if FRAME * 2 in p.read_bytes()]


@pytest.mark.parametrize(
    ("body", "path"),
    [
        (FRAME * 2400, SOUND),  # over the size
        ((bytes.fromhex("fffb1064") + bytes(100)) * 2400, SOUND),  # small, but over a minute
        (b"<html>something else</html>", SOUND),
        (MP3, "https://other.example/recaptcha/api2/payload/audio.mp3?"),
    ],
)
async def test_what_is_no_short_recording_is_not_passed_on(site, body: bytes, path: str):
    tool, pages = site
    asked = await hearing(tool, pages, body, path)
    assert await tool.captcha_listen() == {"outcome": "failed", "sound": ""}
    if "other" in path:
        # the page's own player may ask for it; the browser is never sent there by us
        assert len(asked) <= 1


async def test_a_provider_that_gives_no_recording_and_captchas_without_one(site):
    tool, pages = site
    pages[BFRAME] = TASK.replace(
        'id="recaptcha-audio-button"',
        'id="recaptcha-audio-button" onclick="document.body.innerHTML='
        "'<div class=rc-doscaptcha-header>Later</div>'\"",
    )
    await tool.backend.goto("https://shop.example/")
    assert (await tool.captcha_listen())["outcome"] == "refused"
    await tool.backend.goto("https://amt.example/")
    assert (await tool.captcha_listen())["outcome"] == "no_audio"
    assert not (await tool.captcha_here())["listen"]
    await tool.backend.goto("https://leer.example/")
    assert (await tool.captcha_listen())["outcome"] == "none"
    assert (await tool.captcha_answer("7"))["outcome"] == "gone"


async def test_after_listening_the_model_gets_the_pictures_again(site, tmp_path: Path):
    tool, pages = site
    await hearing(tool, pages)
    pages[BFRAME] += (
        '<button id="recaptcha-image-button" onclick="document.querySelector(\'table\').hidden = '
        "false; this.dataset.on = 1; document.getElementById('say').hidden = true\">Bild</button>"
    )
    await tool.backend.goto("https://shop.example/")
    assert (await tool.captcha_listen())["outcome"] == "ready"
    llm = MockLLM([says(tiles=[])] * 4)
    await press(tool, rules(tmp_path), llm)
    frame = (await find(tool.backend.page)).frame
    assert await frame.evaluate("document.getElementById('recaptcha-image-button').dataset.on")


def test_listening_belongs_to_the_person_who_has_the_page(server, monkeypatch: pytest.MonkeyPatch):
    client, svc = server
    give_back = [False]

    async def listen(_: Any, *, another: bool = False) -> dict[str, str]:
        if give_back[0]:
            svc.app.holds.release("main", "browser")
        return {"outcome": "ready", "sound": "x" if another else "y"}

    async def answer(_: Any, text: str) -> dict[str, str]:
        return {"outcome": "solved" if text == "7 3" else "again", "sound": ""}

    monkeypatch.setattr(Browser, "captcha_listen", listen)
    monkeypatch.setattr(Browser, "captcha_answer", answer)
    client.put("/api/connections/browser", json={"enabled": True})
    hear, say = "/api/browser/main/captcha/listen", "/api/browser/main/captcha/answer"
    assert client.post(hear, json={}).status_code == 409
    assert client.post(say, json={"text": "7 3"}).status_code == 409
    client.post("/api/holds", json={"thread": "main", "tool": "browser"})
    # the person's own solving needs no switch
    heard = client.post(hear, json={"another": True})
    assert heard.json()["sound"] == "x" and "no-store" in heard.headers["cache-control"]
    assert client.post(say, json={"text": "7 3"}).json()["outcome"] == "solved"
    assert client.post(say, json={"text": ""}).status_code == 422
    # given back while it loaded: nobody gets it
    give_back[0] = True
    gone = client.post(hear, json={})
    assert gone.status_code == 409 and "sound" not in gone.text
    client.headers.pop("Authorization")
    assert client.post(hear, json={}).status_code == 401
