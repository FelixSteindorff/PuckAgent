"""The page as real controls: what is read, what a person can do with it, and that what they
type reaches the page and nothing else. Runs against a real Chromium where one is installed;
the sites are answered from memory."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from loguru import logger
from pydantic import SecretStr

from nanomuse.agent.holds import Holds
from nanomuse.permissions import Kind
from nanomuse.tools import browser_page
from nanomuse.tools.browser import Browser, PrivateFill, press_kind
from nanomuse.tools.browser_backends import BrowserBackend, PlaywrightBackend
from nanomuse.tools.browser_sites import SignedIn, overview, site_of

SECRET = "hunter2-Zebra"

LOGIN = """<!doctype html><html lang="de"><title>Laden</title>
<style>.fake{display:none} .drawn{cursor:pointer} .tile{cursor:pointer}</style>
<header><nav aria-label="Haupt"><ul><li><a href="/start">Start</a></li><li><a href="/hilfe"><img src="x" alt="Hilfe"></a></li></ul></nav></header>
<main><h1>Anmelden</h1><p>Willkommen <b>zurück</b> im Laden.</p>
<form action="/konto" onsubmit="event.preventDefault(); out.innerHTML = pw.value === 'richtig' ? '' : '<div role=alert>Falsches Passwort</div>'; sent.push([user.value, pw.value, event.submitter ? event.submitter.id : 'enter'])">
<label for="user">E-Mail</label><input id="user" type="email" required value="vorher@example.org">
<label>Passwort <input id="pw" type="password" aria-describedby="hint"></label><span id="hint">Mindestens acht Zeichen</span>
<button type="button" id="show" onclick="pw.type='text'">Passwort zeigen</button>
<label class="drawn"><input class="fake" type="checkbox" id="keep"><i></i>Angemeldet bleiben, siehe <a href="/agb">Bedingungen</a></label>
<fieldset><legend>Lieferung</legend><label><input type="radio" name="how" checked> Post</label><label><input type="radio" name="how"> Bote</label></fieldset>
<label>Land <select id="land"><option>Deutschland<option>Österreich</select></label>
<label>Bestätigungscode <input id="code" name="code" inputmode="numeric" value="998877"></label>
<div id="out"></div><button id="go" disabled>Weiter</button></form>
<div class="tile" id="tile">Kachel ohne Rolle</div>
<table><tr><th>Artikel<th>Preis<tr><td>Brot<td>3 Euro</table>
<div aria-hidden="true">versteckt</div><p hidden>auch versteckt</p>
<span id="host"></span>
<iframe title="Prüfung" src="https://frame.example/box" width="300" height="80"></iframe></main>
<script>const out = document.getElementById('out'), pw = document.getElementById('pw'), user = document.getElementById('user'); window.sent = [];
pw.addEventListener('input', () => { document.getElementById('go').disabled = !pw.value; });
document.getElementById('tile').addEventListener('click', () => { document.getElementById('tile').textContent = 'Kachel gedrückt'; });
document.getElementById('host').attachShadow({mode: 'open'}).innerHTML = '<button onclick="this.textContent=\\'Schatten gedrückt\\'">Im Schatten</button>';</script>"""
FRAME = """<title>box</title><label><input type="checkbox" id="human"> Ich bin ein Mensch</label><label>Karte <input id="card" autocomplete="cc-number"></label>"""
BOXES = (
    "<title>Code</title>"
    + "".join(
        f"<input class=o maxlength=1 aria-label='Ziffer {i}' oninput=\"this.value && this.nextElementSibling && this.nextElementSibling.focus()\">"
        for i in range(1, 5)
    )
    + "<a href='https://window.example/' target=_blank>Mit Fenster anmelden</a><script>alert('Bitte Code eingeben')</script>"
)
COOKIES = "<div style='position:fixed;bottom:0'><p>Wir nutzen Cookies für die Statistik und für Werbung in diesem Laden.</p><button>OK</button><button>Auswahl bestätigen</button></div>"
#: shops drawn by a script: no form anywhere
TILL = f"""<title>Kasse</title><header>Laden <input type=search aria-label=Suche><button>Suchen</button></header>
<main><section><h2>Lieferadresse</h2><p>Kim, Beispielweg 1</p><label><input type=radio name=z> PayPal</label></section>
<aside><p>Kopfhörer 59,00 €</p><p>Gesamtsumme</p><p>63,99 €</p></aside>
<div><div><button>Weiter</button><a href="/start">Zurück zum Warenkorb</a><button>Gutschein einlösen</button></div></div></main>{COOKIES}"""
PRODUCT = f"""<title>Kopfhörer Z3</title><header><a href="/kasse">Zur Kasse</a><div>Warenkorb Zwischensumme 0,00 €</div></header>
<main><h1>Kopfhörer Z3</h1><p>59,00 € inkl. MwSt. zzgl. Versandkosten</p><button>In den Warenkorb</button>
<div><button>Weiter</button> Bild 1 von 5</div></main>{COOKIES}"""
CARD = "<title>Laden</title><div><label>Karte <input autocomplete=cc-number></label></div><div><button>Fertig</button><button>Teilen</button></div>"
PAGES = {
    "https://shop.example/": LOGIN,
    "https://frame.example/box": FRAME,
    "https://shop.example/code": BOXES,
    "https://shop.example/bezahlen": TILL,
    "https://shop.example/kopfhoerer": PRODUCT,
    "https://shop.example/karte": CARD,
    "https://window.example/": "<title>Fenster</title><h1>Fremde Anmeldung</h1>",
}


@pytest.fixture
async def shop(tmp_path: Path) -> AsyncIterator[tuple[Browser, Any]]:
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("Chromium is not installed")
    tool = Browser(workspace=tmp_path)
    backend = PlaywrightBackend(tool.profile_dir)
    await backend.ensure()
    tool._backend = backend

    async def allowed(_url: str) -> bool:
        return True

    tool._url_allowed = allowed  # type: ignore[method-assign]

    async def answer(route: Any) -> None:
        body = PAGES.get(route.request.url)
        await route.fulfill(
            status=200 if body else 404, body=body or "", content_type="text/html; charset=utf-8"
        )

    # installed as the guard would be, so that nothing leaves the machine
    await backend._context.route("**/*", answer)
    backend._guard_installed = True
    await backend.goto("https://shop.example/")
    yield tool, backend
    await tool.cleanup()


def nodes(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The tree as one list, in reading order."""
    out: list[dict[str, Any]] = []
    for n in items:
        out.append(n)
        out += nodes(n.get("items") or [])
        for row in n.get("rows") or []:
            for cell in row.get("cells") or [row]:
                out += nodes(cell["items"])
    return out


def find(page: dict[str, Any], kind: str, name: str = "") -> dict[str, Any]:
    return next(
        n for n in nodes(page["items"]) if n["k"] == kind and name in str(n.get("name") or "")
    )


async def test_everything_a_person_needs_has_a_kind_a_name_and_a_state(shop):
    tool, _ = shop
    page = await tool.user_page()
    assert (page["title"], page["lang"], page["cut"]) == ("Laden", "de", False)
    all_nodes = nodes(page["items"])
    [h1] = [n for n in all_nodes if n["k"] == "heading"]
    assert h1["level"] == 1 and h1["items"][0]["text"] == "Anmelden"
    texts = [n["text"] for n in all_nodes if n["k"] == "text"]
    assert "Willkommen zurück im Laden." in texts
    assert not any("versteckt" in t for t in texts)
    assert [n["role"] for n in all_nodes if n["k"] == "region"][:3] == [
        "banner",
        "navigation",
        "main",
    ]
    assert find(page, "link", "Hilfe") and find(page, "button", "Im Schatten")

    mail = find(page, "field", "E-Mail")
    assert mail["value"] == "vorher@example.org" and mail["required"] and mail["type"] == "email"
    word = find(page, "field", "Passwort")
    assert word["purpose"] == "password" and word["secret"] and not word["filled"]
    # said with the field and not a second time beside it
    assert word["desc"] == "Mindestens acht Zeichen" and "Mindestens acht Zeichen" not in texts
    # the label is the field's name and is not said a second time
    assert not any(t in ("E-Mail", "Passwort", "Bestätigungscode") for t in texts)

    # a drawn check box whose real one is not on the screen, and the link in its label
    assert find(page, "checkbox", "Angemeldet bleiben")["checked"] is False
    assert find(page, "link", "Bedingungen")
    assert find(page, "group", "Lieferung") and find(page, "radio", "Post")["checked"] is True
    assert find(page, "radio", "Post")["group"] == find(page, "radio", "Bote")["group"]
    assert [o["label"] for o in find(page, "select", "Land")["options"]] == [
        "Deutschland",
        "Österreich",
    ]
    assert find(page, "button", "Weiter")["disabled"] and find(page, "button", "Kachel")
    table = next(n for n in all_nodes if n["k"] == "table")
    assert table["rows"][0]["cells"][0]["head"] and not table["rows"][1]["cells"][0]["head"]
    # another site's frame, at its place in the page
    assert find(page, "frame", "Prüfung")["items"] and find(page, "checkbox", "Mensch")


async def test_a_person_signs_in_with_controls_alone(shop):
    tool, backend = shop
    page = await tool.user_page()
    word = find(page, "field", "Passwort")["id"]
    page = await tool.user_page_action("fill", ref=word, text="falsch")
    # what was drawn anew keeps its ref, so a client can keep the focus
    assert find(page, "field", "Passwort")["id"] == word
    assert find(page, "field", "Passwort")["filled"]
    assert "disabled" not in find(page, "button", "Weiter")
    page = await tool.user_page_action("click", ref=find(page, "button", "Weiter")["id"])
    alert = find(page, "alert")
    assert alert["items"][0]["text"] == "Falsches Passwort"
    page = await tool.user_page_action("fill", ref=word, text="richtig", enter=True)
    assert not any(n["k"] == "alert" for n in nodes(page["items"]))
    assert await backend.evaluate("() => sent") == [
        ["vorher@example.org", "falsch", "go"],
        ["vorher@example.org", "richtig", "go"],
    ]

    for kind, name in (("checkbox", "Angemeldet"), ("checkbox", "Mensch"), ("radio", "Bote")):
        page = await tool.user_page_action("click", ref=find(page, kind, name)["id"])
        assert find(page, kind, name)["checked"] is True, name
    page = await tool.user_page_action("select", ref=find(page, "select", "Land")["id"], values=[1])
    assert [o["selected"] for o in find(page, "select", "Land")["options"]] == [False, True]
    page = await tool.user_page_action("click", ref=find(page, "button", "Kachel")["id"])
    assert find(page, "button", "Kachel gedrückt")
    page = await tool.user_page_action("click", ref=find(page, "button", "Im Schatten")["id"])
    assert find(page, "button", "Schatten gedrückt")


async def test_a_click_never_lands_on_the_next_page(shop):
    tool, _ = shop
    old = find(await tool.user_page(), "button", "Weiter")["id"]
    page = await tool.user_page_action("navigate", url="https://shop.example/code")
    assert page["title"] == "Code" and page["said"] == ["Bitte Code eingeben"]
    page = await tool.user_page_action("click", ref=old)
    assert page["note"] == browser_page.GONE and page["title"] == "Code"
    with pytest.raises(ValueError):
        await tool.user_page_action("click", ref="d1-1; alert(1)")
    with pytest.raises(ValueError):
        await tool.user_page_action("key", key="Control+L")


async def test_a_code_spreads_over_its_boxes_and_a_window_comes_to_the_front(shop):
    tool, backend = shop
    page = await tool.user_page_action("navigate", url="https://shop.example/code")
    first = find(page, "field", "Ziffer 1")
    assert first["secret"] and first["purpose"] == "code"
    await tool.user_page_action("fill", ref=first["id"], text="4711")
    boxes = "() => Array.from(document.querySelectorAll('.o'), e => e.value).join('')"
    assert await backend.evaluate(boxes) == "4711"

    page = await tool.user_page_action("click", ref=find(await tool.user_page(), "link")["id"])
    for _ in range(20):
        if page["title"] == "Fenster":
            break
        await asyncio.sleep(0.1)
        page = await tool.user_page()
    assert page["title"] == "Fenster"
    page = await tool.user_page_action("back")
    assert page["title"] == "Code"


async def test_what_is_typed_reaches_the_page_and_nothing_else(shop, tmp_path: Path):
    tool, backend = shop
    seen: list[str] = []
    sink = logger.add(seen.append, level="TRACE")
    try:
        page = await tool.user_page()
        ids = {n: find(page, "field", n)["id"] for n in ("E-Mail", "Passwort", "Karte")}
        answers = [page]
        answers.append(await tool.user_page_action("fill", ref=ids["Passwort"], text=SECRET))
        answers.append(await tool.user_page_action("fill", ref=ids["Karte"], text="4000" + SECRET))
        # "show password" makes it an ordinary text field; its content stays unsaid
        show = find(page, "button", "Passwort zeigen")["id"]
        answers.append(await tool.user_page_action("click", ref=show))
        assert await backend.evaluate("() => pw.type + pw.value") == "text" + SECRET
        await tool.user_page_action("fill", ref=ids["E-Mail"], text="ich-" + SECRET)
        for answer in answers:
            assert SECRET not in str(answer) and "998877" not in str(answer)

        # the model learns that the fields are filled, not with what, the user name included
        state = await tool.execute(action="extract")
        assert SECRET not in state.output and "998877" not in state.output
        assert "Passwort (filled in)" in state.output and "E-Mail (filled in)" in state.output
        assert "used the page themselves" in state.output
        # nor how long it was, when it is typed over the picture
        await backend.evaluate("() => { pw.value = ''; pw.focus() }")
        await tool.user_action("type", text=SECRET)
        state = await tool.execute(action="extract")
        assert SECRET not in state.output and str(len(SECRET)) + " char" not in state.output
    finally:
        logger.remove(sink)
    assert SECRET not in "".join(seen)
    assert SignedIn(tool.profile_dir).all().keys() == {"shop.example"}


async def test_the_model_still_reads_the_fields_nobody_typed_in(shop):
    tool, _ = shop
    state = await tool.execute(action="extract")
    assert "<input type=email> E-Mail = 'vorher@example.org'" in state.output
    assert "998877" not in state.output


async def test_a_vault_fills_only_the_site_it_is_for(shop):
    tool, backend = shop
    page = await tool.user_page()
    fields = {n["purpose"]: n["id"] for n in nodes(page["items"]) if n.get("purpose")}
    fills = [
        PrivateFill(ref=fields["username"], value=SecretStr("me@example.org")),
        PrivateFill(ref=fields["password"], value=SecretStr(SECRET)),
    ]
    assert SECRET not in repr(fills)
    for origin in ("https://evil.example", "http://shop.example", "https://frame.example"):
        with pytest.raises(PermissionError):
            await tool.fill_private(fills, origin=origin)
    with pytest.raises(ValueError):
        await tool.fill_private(fills, origin="https://shop.example/path")
    assert await backend.evaluate("() => pw.value") == ""

    # nothing looks at the page meanwhile: neither the agent, nor the person's view, nor a frame
    order: list[str] = []
    write = tool._write_unseen

    async def slowly(*args: Any, **kwargs: Any) -> None:
        await asyncio.sleep(0.1)
        await write(*args, **kwargs)
        order.append("wrote")

    tool._write_unseen = slowly  # type: ignore[method-assign]

    async def look(call: Any, name: str) -> None:
        await call
        order.append(name)

    filling = asyncio.ensure_future(tool.fill_private(fills, origin="https://shop.example"))
    await asyncio.sleep(0.02)
    await asyncio.gather(
        filling,
        look(tool.execute(action="extract"), "agent"),
        look(tool.user_page(), "view"),
        look(tool.user_action("look"), "picture"),
    )
    assert order[:2] == ["wrote", "wrote"] and len(order) == 5
    assert await backend.evaluate("() => user.value + pw.value") == "me@example.org" + SECRET


async def test_nobody_else_uses_the_page_while_a_person_has_it(shop):
    tool, _ = shop
    who = "other"
    holds = Holds(thread_of=lambda: who)
    tool.holds = holds
    tool.hand_over_timeout = 0.05
    hold = holds.open("mine", "browser")
    for call in ({"action": "extract"}, {"action": "close"}, {"action": "screenshot"}):
        result = await tool.execute(**call)
        assert not result.ok and "another conversation" in (result.error or "")
    assert not (await tool.execute(action="hand_over", reason="sign in")).ok
    assert tool.open
    holds.done(hold.id)
    assert (await tool.execute(action="extract")).ok


async def test_a_hand_over_waits_as_long_as_the_person_is_at_it():
    holds = Holds()
    task = asyncio.ensure_future(holds.hand_over("main", "browser", "sign in", timeout=0.2))
    for _ in range(4):
        await asyncio.sleep(0.1)
        holds.touch("main", "browser")
    assert not task.done()
    assert await task is False


async def test_signing_out_of_one_site_keeps_the_others(shop):
    tool, backend = shop
    cookies = [
        {"name": "s", "value": "1", "domain": d, "path": "/"}
        for d in (".shop.example", "login.shop.example", "notshop.example", "other.example")
    ]
    await backend._context.add_cookies(cookies)
    await backend.evaluate("() => localStorage.setItem('token', '1')")
    SignedIn(tool.profile_dir).add("login.shop.example")
    rows = await tool.signed_in_sites()
    assert [(r["site"], r["signed_in"]) for r in rows or []] == [
        ("shop.example", True),
        ("notshop.example", False),
        ("other.example", False),
    ]
    await tool.sign_out_site("shop.example")
    rows = await tool.signed_in_sites()
    assert [r["site"] for r in rows or []] == ["notshop.example", "other.example"]
    assert await backend.url() == "about:blank"
    await backend.goto("https://shop.example/")
    assert await backend.evaluate("() => localStorage.getItem('token')") is None
    with pytest.raises(ValueError):
        await tool.sign_out_site(".*")


def test_sites_are_told_apart():
    assert site_of("mail.example.org") == "example.org" and site_of("a.b.co.uk") == "b.co.uk"
    assert site_of("localhost") == "localhost" and site_of("10.0.0.7") == "10.0.0.7"
    assert overview(["a.example", "a.example"], {"gone.example": "x"}) == [
        {"site": "a.example", "signed_in": False, "since": ""}
    ]


# ----------------------------------------------------------------------------- pictures
COLOURS = """<title>Farben</title><style>*{margin:0;border:0;padding:0;box-sizing:border-box}
input,textarea,div,iframe{position:absolute;left:0;width:200px;height:50px;background:#f00;color:#f00}</style>
<input id=a style="top:0"><textarea id=b style="top:50px"></textarea>
<div id=c contenteditable style="top:100px"></div><div id=host style="top:150px"></div>
<input id=e placeholder=leer style="top:200px;background:#0f0"><iframe src="https://frame.example/red" style="top:250px"></iframe>
<script>host.attachShadow({mode:'open'}).innerHTML='<input style="width:200px;height:50px;border:0;background:#f00">'</script>"""
RED = "<style>*{margin:0;border:0}input{width:200px;height:50px;background:#f00}</style><input>"


def reds(jpeg: bytes) -> list[int]:
    """Which of the six rows, 50 pixels each, still show the red of a field."""
    import io

    from PIL import Image

    im = Image.open(io.BytesIO(jpeg)).convert("RGB")
    rows = []
    for i in range(6):
        r, g, b = im.getpixel((100, i * 50 + 25))  # type: ignore[misc]
        if r > 200 and g < 60 and b < 60:
            rows.append(i)
    return rows


async def test_a_picture_covers_what_a_person_or_a_vault_filled_in(
    shop, tmp_path: Path, monkeypatch
):
    tool, backend = shop
    monkeypatch.setitem(PAGES, "https://shop.example/red", COLOURS)
    monkeypatch.setitem(PAGES, "https://frame.example/red", RED)
    await backend.goto("https://shop.example/red")
    frames: list[Any] = []
    tool.on_frame = frames.append
    tool.holds = Holds()
    await tool.execute(action="extract")
    assert reds(frames[-1].jpeg) == [0, 1, 2, 3, 5]

    hold = tool.holds.open("main", "browser")
    page = await tool.user_page()
    first = next(n for n in nodes(page["items"]) if n["k"] == "field")
    await tool.fill_private(
        [PrivateFill(ref=first["id"], value=SecretStr(SECRET))], origin="https://shop.example"
    )
    # their own eyes see it, while they have the page
    await tool.user_action("look", "main")
    assert frames[-1].private and reds(frames[-1].jpeg) == [0, 1, 2, 3, 5]
    tool.holds.done(hold.id)
    await tool.user_action("look", "main")
    assert not frames[-1].private and reds(frames[-1].jpeg) == []
    await tool.execute(action="extract")
    assert not frames[-1].private and reds(frames[-1].jpeg) == []
    saved = await tool.execute(action="screenshot")
    assert reds(Path(saved.system or "").read_bytes()) == []
    # the way for a backend that cannot cover by itself, which covers a frame as a whole
    assert reds(await BrowserBackend.screenshot_covered(backend, 85)) == []
    assert not await backend.evaluate("() => document.querySelector('[data-puck-cover]')")


async def test_words_in_an_editable_part_stay_out_of_the_text_too(shop, monkeypatch):
    tool, backend = shop
    body = "<title>Brief</title><p>Dein Brief</p><div contenteditable=true aria-label=Brief style='color:red'></div>"
    monkeypatch.setitem(PAGES, "https://shop.example/letter", body)
    await backend.goto("https://shop.example/letter")
    page = await tool.user_page()
    await tool.user_page_action("fill", ref=find(page, "field", "Brief")["id"], text=SECRET)
    seen = (await tool.execute(action="extract")).output
    assert "Dein Brief" in seen and "(filled in)" in seen and SECRET not in seen
    style = await backend.evaluate("() => document.querySelector('div').getAttribute('style')")
    assert style == "color:red"


async def test_one_character_sent_as_a_key_is_typing(shop):
    tool, backend = shop
    await backend.evaluate("() => document.getElementById('user').focus()")
    await tool.user_action("key", "main", key="q")
    seen = (await tool.execute(action="extract")).output
    assert "typed into the page" in seen and "pressed q" not in seen


KASSE = """<!doctype html><title>Kasse</title>
<form role="search" action="/suche"><input type="search" aria-label="Suche"><button>Los</button></form>
<a href="/hilfe">Hilfe</a><a href="/weg">Konto löschen</a>
<form method="post" action="/bestellen"><input aria-label="Straße" name="street">
<button id="buy" onclick="event.preventDefault(); this.textContent='Bestellt'">Zahlungspflichtig bestellen</button></form>
<form method="post" action="/chat"><textarea aria-label="Nachricht"></textarea><button type="button"><span>Senden</span></button></form>
<button type="button" onclick="document.getElementById('buy').textContent='Alles löschen'">Mehr</button>"""


async def test_the_gate_reads_the_button_from_the_page(shop, tmp_path: Path):
    """What a press does is asked of the page, and a button that changed is not pressed."""
    from nanomuse.permissions import Kind

    tool, backend = shop
    PAGES["https://shop.example/kasse"] = KASSE
    await backend.goto("https://shop.example/kasse")
    state = (await tool.execute(action="extract")).output

    async def assessed(**args: Any) -> Any:
        await tool.look(args)
        return tool.assess(args)

    def at(name: str) -> int:
        line = next(line for line in state.splitlines() if name in line and line.startswith("["))
        return int(line[1 : line.index("]")])

    expected = {
        "Los": Kind.CHANGE,
        "Hilfe": Kind.READ,
        "Konto löschen": Kind.DESTROY,
        "Zahlungspflichtig": Kind.BUY,
        "Senden": Kind.SEND,
        "Mehr": Kind.CHANGE,
    }
    kinds = {name: (await assessed(action="click", index=at(name))).kind for name in expected}
    assert kinds == expected, state
    buy = await assessed(action="click", index=at("Zahlungspflichtig"))
    assert "Zahlungspflichtig bestellen" in buy.summary and not buy.egress
    typed = await assessed(action="type", index=at("Suche"), text="Tee", submit=True)
    assert typed.kind == Kind.CHANGE and typed.egress
    street = await assessed(action="type", index=at("Straße"), text="Am Hang", submit=True)
    assert street.kind == Kind.BUY
    assert (await assessed(action="type", index=at("Straße"), text="Hang")).kind == Kind.CHANGE
    await backend.evaluate("() => document.querySelector('textarea').focus()")
    assert (await assessed(action="press", key="Control+Enter")).kind == Kind.SEND
    assert (await assessed(action="press", key="Tab")).kind == Kind.CHANGE
    # the page swaps the words of a button between the question and the press
    await tool.look({"action": "click", "index": at("Zahlungspflichtig")})
    await backend.evaluate(
        "() => { document.getElementById('buy').textContent = 'Alles löschen'; }"
    )
    result = await tool.execute(action="click", index=at("Zahlungspflichtig"))
    assert not result.ok and "changed" in result.error
    assert await backend.evaluate("() => document.getElementById('buy').textContent") != "Bestellt"


@pytest.mark.parametrize(
    ("page", "kinds"),
    [
        (
            "bezahlen",
            {
                "Weiter": Kind.BUY,
                "Suchen": Kind.CHANGE,
                "Gutschein einlösen": Kind.CHANGE,
                "Zurück zum Warenkorb": Kind.READ,
                "OK": Kind.CHANGE,
                "Auswahl bestätigen": Kind.CHANGE,
            },
        ),
        (
            "kopfhoerer",
            {
                "Weiter": Kind.CHANGE,
                "In den Warenkorb": Kind.CHANGE,
                "Zur Kasse": Kind.READ,
                "OK": Kind.CHANGE,
            },
        ),
        ("karte", {"Fertig": Kind.BUY, "Teilen": Kind.SEND}),
    ],
)
async def test_a_button_is_judged_by_the_page_it_stands_on(shop, page: str, kinds: dict[str, Kind]):
    tool, backend = shop
    await backend.goto(f"https://shop.example/{page}")
    listed = await backend.evaluate(browser_page.ANNOTATE_JS, 100)
    found = {}
    for row in listed:
        if row["text"] in kinds:
            found[row["text"]] = press_kind(await tool._facts_of(backend, row["i"]), False)
    assert found == kinds
