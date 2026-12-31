"""Filling in a login from the password vault and sending it off (tresor/README.md).

One step, with the browser's lock held from the first look to the last: find the form, ask the
guard for exactly the address the form stands on, write, press the form's button, wait for the
page, empty the fields again. Nobody looks at the page in between, neither the agent nor a
picture, and afterwards the password is not in it any more.

What a value has to get past before it is written:

- the document with the form, and every page around it, is https and on the site the entry is
  for. The guard judges the address; the script that writes compares it again in the same step;
- the field is a password field at that moment: on the screen, changeable, the only one of its
  form and not one for a new password;
- the form sends to the same site.

Until the fields are empty again the browser reaches that site and no other
(``BrowserBackend.only``), so a redirect or a script cannot take the value elsewhere.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from pydantic import SecretStr

from nanomuse import unseen
from nanomuse.logger import logger
from nanomuse.tools import browser_page

if TYPE_CHECKING:
    from nanomuse.tools.browser_backends import BrowserBackend

LOGIN, CODE = "login", "code"
_ANSWER_S = 5.0
_BUTTON_S = 3.0
_SENT_S = 10.0


class LoginRefused(Exception):
    """Nothing was written. The message is for the model and holds no value."""


@dataclass(frozen=True)
class Login:
    """What the guard hands out for one address. ``site``: the registrable domain the entry
    counts for, empty when the host alone does."""

    username: str = ""
    password: SecretStr | None = None
    code: SecretStr | None = None
    site: str = ""


#: asks the guard: the address of the document, and whether there is a password field
Give = Callable[[str, bool], Awaitable[Login]]

_FORM = (
    browser_page._LIB
    + r"""
  const all = root => { let out = Array.from(root.querySelectorAll('input,button,[role=button]')); for (const e of root.querySelectorAll('*')) if (e.shadowRoot) out = out.concat(all(e.shadowRoot)); return out; };
  const shown = e => {
    if (!e.isConnected || (e.checkVisibility && !e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}))) return false;
    const r = e.getBoundingClientRect();
    return r.width >= 8 && r.height >= 8 && r.right + scrollX > 0 && r.bottom + scrollY > 0;
  };
  const about = e => [fieldName(e), attr(e, 'name'), e.id, attr(e, 'placeholder')].join(' ').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[_-]/g, ' ').toLowerCase();
  const ONCE = /one.?time|\botp\b|totp|2fa|mfa|two.?factor|zwei.?faktor|einmal|authenticat|verif|best(ä|ae)tigungs|sicherheitscode|security.?code|\btan\b|验证码|驗證碼|認証コード|确认码/;
  const PAY = /cvv|cvc|card|karte|iban/;
  const usable = e => e.localName === 'input' && !e.disabled && !e.readOnly && shown(e);
  const isPass = e => e.type === 'password' && !/one-time-code/.test(attr(e, 'autocomplete')) && !(ONCE.test(about(e)) && !/passwor|kennwor/.test(about(e)));
  const isText = e => /^(text|email|tel)$/.test(e.type);
  const isCode = e => /^(text|tel|number|password)$/.test(e.type) && !PAY.test(about(e))
    && (/one-time-code/.test(attr(e, 'autocomplete')) || ONCE.test(about(e)) || (ANYCODE.test(about(e)) && !NOCODE.test(about(e))));
  const isBox = e => /^(text|tel|number|password)$/.test(e.type) && e.maxLength === 1;
  // where a form sends, read past anything the page called "action" or "method"
  const target = (form, by) => {
    const own = (e, a) => e && Element.prototype.getAttribute.call(e, a);
    const raw = own(by, 'formaction') || own(form, 'action') || '';
    let to = null; try { to = new URL(raw.trim() || location.href, document.baseURI); } catch (_) { /* no address */ }
    return {to: to ? to.href : '', get: (own(by, 'formmethod') || own(form, 'method') || 'get').toLowerCase() !== 'post'};
  };
  const around = () => Array.from(location.ancestorOrigins || []);
  const here = () => ({doc: S.doc, href: location.href, around: around(), secure: location.protocol === 'https:' && self.origin === location.origin});
"""
)

LOOK_JS = (
    "(what) => {"
    + _FORM
    + r"""
  const fields = all(document).filter(usable), out = {...here(), kind: '', fields: [], send: ''};
  const pick = (kind, list) => ({...out, kind, fields: list.map(number), send: target(list[0].form).to});
  if (what === 'code') {
    const boxes = fields.filter(isBox);
    if (boxes.length >= 4 && boxes.every(e => e.form === boxes[0].form)) return pick('code', boxes);
    const codes = fields.filter(isCode);
    return codes.length === 1 ? pick('code', codes) : {...out, kind: codes.length ? 'several' : ''};
  }
  const forms = new Map();
  for (const e of fields.filter(isPass)) forms.set(e.form, [...(forms.get(e.form) || []), e]);
  // two password fields, or one for a new password: somebody signs up or changes theirs
  const logins = [...forms.values()].filter(l => l.length === 1 && !/new-password/.test(attr(l[0], 'autocomplete')));
  const NAME = /user|benutzer|nutzer|login|log.?in|anmelde|e-?mail|kunden|account|konto|用户|用戶|账号|ユーザ|メール/;
  if (forms.size) {
    if (logins.length !== 1) return {...out, kind: logins.length ? 'several' : 'new'};
    const pass = logins[0][0];
    const before = fields.filter(e => e.form === pass.form && isText(e) && !isCode(e) && (pass.compareDocumentPosition(e) & 2));
    const user = before.filter(e => /username|email/.test(attr(e, 'autocomplete')) || NAME.test(about(e))).pop() || before.pop();
    return pick('password', user ? [pass, user] : [pass]);
  }
  const list = /newsletter|subscri|abonn|search|suche/;
  let names = fields.filter(e => isText(e) && !isCode(e) && (/\busername\b/.test(attr(e, 'autocomplete')) || NAME.test(about(e)) || e.type === 'email')
    && !list.test(about(e) + ' ' + (e.form ? [e.form.id, attr(e.form, 'name'), attr(e.form, 'class'), attr(e.form, 'action')].join(' ').toLowerCase() : '')));
  if (names.length > 1) names = names.filter(e => /\busername\b/.test(attr(e, 'autocomplete')));
  return names.length === 1 ? pick('username', names) : out;
}"""
)

# Everything is looked at again in the step that writes: between the guard's answer and now
# the page may have turned into something else.
WRITE_JS = (
    "(a) => {"
    + _FORM
    + r"""
  if (S.doc !== a.doc || location.href !== a.href || around().join() !== a.around.join() || !here().secure) return 'moved';
  const els = a.fields.map(n => { const w = S.els.get(n); return w && w.deref(); });
  const fits = () => els.every(e => e && usable(e)) && (a.kind === 'code' ? els.every(e => isCode(e) || isBox(e)) : a.kind === 'password' ? isPass(els[0]) && isText(els[1] || {type: 'text'}) : isText(els[0]))
    && target(els[0].form).to === a.send;
  if (!fits()) return 'changed';
  const home = u => { try { const x = new URL(u); return x.protocol === 'https:' && (x.hostname === location.hostname || (!!a.site && (x.hostname === a.site || x.hostname.endsWith('.' + a.site)))); } catch (_) { return false; } };
  // the last word on where the form goes, after the page's own handlers had theirs
  S.stopped = '';
  const check = ev => {
    if (ev.defaultPrevented || !els.some(e => e.form === ev.target)) return;
    const t = target(ev.target, ev.submitter);
    if (!home(t.to)) { ev.preventDefault(); S.stopped = 'elsewhere'; }
    else if (t.get && a.kind === 'password') { ev.preventDefault(); S.stopped = 'address'; }
  };
  for (const at of new Set([window, els[0].getRootNode()])) if (at !== document) at.addEventListener('submit', check);
  S.unwatch = () => { for (const at of [window, els[0].getRootNode()]) at.removeEventListener('submit', check); };
  const put = (e, v) => {
    S.secret.add(e);
    e.focus();
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(e, v);
    e.dispatchEvent(new InputEvent('input', {bubbles: true, composed: true, inputType: 'insertText', data: null}));
    e.dispatchEvent(new Event('change', {bubbles: true}));
  };
  if (a.kind === 'password') {
    if (els[1] && a.username) put(els[1], a.username);
    // the page has just had its say about the user name
    if (location.href !== a.href || !fits()) return 'changed';
    put(els[0], a.value);
  } else if (els.length > 1) {
    for (let i = 0; i < els.length; i++) { if (location.href !== a.href || !usable(els[i])) return 'changed'; put(els[i], a.value[i]); }
  } else {
    if (els[0].maxLength > 0 && a.value.length > els[0].maxLength) return 'short';
    put(els[0], a.value);
  }
  return '';
}"""
)

#: the button that sends the form: its number, 0 to wait for (it is still grey), -1 for none
BUTTON_JS = (
    "(a) => {"
    + _FORM
    + r"""
  if (S.doc !== a.doc) return null;
  const e = (S.els.get(a.fields[0]) || {deref() {}}).deref();
  if (!e || !shown(e)) return null;
  const NOT = /forgot|vergessen|google|apple|facebook|microsoft|github|passkey|regist|sign.?up|create|erstellen|show|zeig|anzeigen|cancel|abbrechen|resend|erneut|忘记|注册|忘れ|登録/;
  const SEND = /log.?in|sign.?in|anmeld|einlogg|weiter|continue|next|submit|senden|best(ä|ae)tig|verify|confirm|prüfen|登录|登入|继续|下一步|确认|ログイン|続|次へ|確認|送信/;
  const say = b => (nameOf(b) + ' ' + b.id).toLowerCase();
  const buttons = all(document).filter(b => (b.localName !== 'input' || PRESS.has(b.type)) && b.type !== 'reset' && shown(b));
  const sends = b => b.type === 'submit' || b.type === 'image';
  let list = e.form ? buttons.filter(b => b.form === e.form && sends(b)) : [];
  if (list.length > 1) { const some = list.filter(b => !NOT.test(say(b))); if (some.length) list = some; }
  if (!list.length) list = buttons.filter(b => (!e.form || e.form.contains(b)) && SEND.test(say(b)) && !NOT.test(say(b)) && (e.compareDocumentPosition(b) & 4));
  if (!list.length) return -1;
  const b = list[0];
  return b.disabled || b.getAttribute('aria-disabled') === 'true' ? 0 : number(b);
}"""
)
#: what became of the form: null when the page or the field is gone
STILL_JS = (
    "(a) => {"
    + _FORM
    + r"""
  if (S.doc !== a.doc) return null;
  const e = (S.els.get(a.fields[0]) || {deref() {}}).deref();
  return S.stopped || (e && shown(e) ? 'here' : null);
}"""
)
WIPE_JS = (
    "(a) => {"
    + _FORM
    + r"""
  if (S.doc !== a.doc) return true;
  if (S.unwatch) { S.unwatch(); delete S.unwatch; }
  delete S.stopped;
  if (a.kind === 'username') return true;
  for (const n of a.kind === 'code' ? a.fields : a.fields.slice(0, 1)) {
    const e = (S.els.get(n) || {deref() {}}).deref();
    if (!e || !e.value) continue;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(e, '');
    // told like a deletion: a framework that keeps the value itself would put it back
    try { e.dispatchEvent(new InputEvent('input', {bubbles: true, composed: true, inputType: 'deleteContentBackward'})); e.dispatchEvent(new Event('change', {bubbles: true})); } catch (_) { /* the page's own trouble */ }
    if (e.value) e.remove();
  }
  return true;
}"""
)

_REASONS = {
    "": "There is no sign-in form on the page. Open the sign-in page first; when it only shows "
    "after a click, click that.",
    "code": "There is no field for a one-time code on the page.",
    "several": "There is more than one form of this kind on the page. Open the page that is only "
    "for signing in, or hand the browser over with `hand_over`.",
    "new": "The page asks for a new password. A saved login is only for signing in.",
    "insecure": "The form is not on an ordinary https page. Nothing was filled in.",
    "framed": "The sign-in form stands inside a page of another site. Nothing was filled in. "
    "Open the sign-in page itself.",
    "elsewhere": "The form sends what is entered to another site. Nothing was filled in. Tell the "
    "person.",
    "moved": "The page changed just before the login was filled in. Look at it again.",
    "changed": "The form changed while it was being filled in. Nothing was sent. Look at the page "
    "again.",
    "short": "The code does not fit into the field. Hand the browser over with `hand_over`.",
}


def _refused(why: str) -> LoginRefused:
    return LoginRefused(_REASONS.get(why, _REASONS["changed"]))


def home_of(host: str, site: str) -> Callable[[str], bool]:
    """Whether a host belongs to what an entry is for: the page's own, or one of its site."""

    def at_home(other: str) -> bool:
        other = other.rstrip(".").lower()
        return bool(other) and (
            other == host or (bool(site) and (other == site or other.endswith("." + site)))
        )

    return at_home


def _https_at(at_home: Callable[[str], bool], url: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme == "https" and at_home(parts.hostname or "")
    except ValueError:
        return False


async def _look(page: Any, what: str) -> list[tuple[Any, dict[str, Any]]]:
    """The frames with a form of this kind, the page itself first."""

    async def one(frame: Any) -> Any:
        return await asyncio.wait_for(frame.evaluate(LOOK_JS, what), _ANSWER_S)

    frames = list(page.frames)[:40]
    looks = await asyncio.gather(*(one(f) for f in frames), return_exceptions=True)
    return [(f, x) for f, x in zip(frames, looks, strict=True) if isinstance(x, dict) and x["kind"]]


async def fill(backend: BrowserBackend, what: str, give: Give) -> str:
    """Fill in and send. Answers how it went: ``sent``, ``still`` (the form is still there),
    ``username`` (the password is asked for on the next page), ``elsewhere`` or ``address``
    (stopped before sending). The caller holds the browser's lock."""
    page = backend.page
    found = await _look(page, what)
    for kinds in (("password", "username", "code"), ("several", "new")):
        if some := [(f, x) for f, x in found if x["kind"] in kinds]:
            break
    else:
        raise _refused("code" if what == CODE else "")
    # a field for a password anywhere counts before one for a user name
    frame, form = min(some, key=lambda pair: pair[1]["kind"] == "username")
    if not form["fields"]:
        raise _refused(form["kind"])
    if not form["secure"]:
        raise _refused("insecure")

    login = await give(str(form["href"]), form["kind"] == "password")
    secret = login.code if form["kind"] == "code" else login.password
    value = login.username if form["kind"] == "username" else ""
    if secret is not None and form["kind"] != "username":
        value = secret.get_secret_value()
    if not value:
        raise LoginRefused("The entry has nothing for this field.")
    at_home = home_of((urlsplit(form["href"]).hostname or "").lower(), login.site)
    if not all(_https_at(at_home, origin) for origin in form["around"]):
        raise _refused("framed")
    if not _https_at(at_home, form["send"]):
        raise _refused("elsewhere")
    if form["kind"] == "code" and len(form["fields"]) not in (1, len(value)):
        raise _refused("short")
    if form["kind"] != "username":
        # hidden from the moment before it is anywhere
        unseen.keep(value, at_home, seconds=unseen.CODE_S if form["kind"] == "code" else None)

    arg = {**form, "value": value, "username": login.username, "site": login.site}
    names = {"doc": form["doc"], "fields": form["fields"], "kind": form["kind"]}
    async with backend.only(at_home):
        try:
            return await _write_and_send(backend, page, frame, arg, names)
        finally:
            # also when the person pressed stop in the middle of it
            await asyncio.shield(_wipe(backend, frame, names))


async def _ask(frame: Any, js: str, arg: Any) -> Any:
    """An answer of the page, None once it is gone. No error with the page's words in it."""
    try:
        return await asyncio.wait_for(frame.evaluate(js, arg), _ANSWER_S)
    except TimeoutError:
        raise LoginRefused("The page does not answer.") from None
    except Exception as exc:  # noqa: BLE001 - its text could quote what was written
        logger.debug("login: {}", type(exc).__name__)
        return None


async def _write_and_send(
    backend: BrowserBackend, page: Any, frame: Any, arg: dict[str, Any], names: dict[str, Any]
) -> str:
    said = await _ask(frame, WRITE_JS, arg)
    if said is None or said:
        raise _refused(str(said or "moved"))
    loop = asyncio.get_running_loop()
    if arg["kind"] == "code":
        # many pages send a code by themselves once it is complete
        await asyncio.sleep(0.8)
    until = loop.time() + _BUTTON_S
    while (button := await _ask(frame, BUTTON_JS, names)) == 0 and loop.time() < until:
        await asyncio.sleep(0.1)
    if button and button > 0:
        await backend.click_doc(arg["doc"], {"doc": arg["doc"], "n": button})
    elif button is not None:
        focused = await _ask(
            frame, browser_page.FOCUS_JS, {"doc": arg["doc"], "n": arg["fields"][-1]}
        )
        if focused:
            await page.keyboard.press("Enter")

    until = loop.time() + _SENT_S
    while (state := await _ask(frame, STILL_JS, names)) == "here" and loop.time() < until:
        await asyncio.sleep(0.2)
    if state in ("elsewhere", "address"):
        return str(state)
    if state is None:
        await backend.settle(10_000)
    if arg["kind"] == "username":
        return "username"
    return "still" if state == "here" else "sent"


async def _wipe(backend: BrowserBackend, frame: Any, names: dict[str, Any]) -> None:
    """Take the value out of the page. A page that does not let go of it is closed."""
    if frame.is_detached():
        return
    try:
        await asyncio.wait_for(frame.evaluate(WIPE_JS, names), _ANSWER_S)
        return
    except Exception as exc:  # noqa: BLE001 - it went away, or hangs
        logger.debug("login: {}", type(exc).__name__)
    try:
        await asyncio.wait_for(frame.evaluate(WIPE_JS, names), _ANSWER_S)
    except Exception:  # noqa: BLE001
        logger.warning("login: the page did not answer any more, the browser is closed")
        await backend.close()


#: what of a page a picture could show: its words, also those in shadow trees, and its fields
SHOWS_JS = r"""() => {
  const out = [document.title, document.body ? document.body.innerText : ''];
  const go = root => {
    for (const e of root.querySelectorAll('*')) {
      if (e.localName === 'input' || e.localName === 'textarea') out.push(e.value || '', e.placeholder || '');
      if (e.shadowRoot) { for (const c of e.shadowRoot.children) out.push(c.innerText || ''); go(e.shadowRoot); }
    }
  };
  go(document);
  return out.join('\n').slice(0, 3000000);
}"""


async def shows(backend: BrowserBackend) -> bool:
    """Whether the page shows a hidden value somewhere. In doubt it does."""
    if not unseen.anything():
        return False
    page = backend.page
    if page is None:
        return unseen.holds(str(await backend.evaluate(SHOWS_JS) or ""))

    async def one(frame: Any) -> bool:
        try:
            text = await asyncio.wait_for(frame.evaluate(SHOWS_JS), _ANSWER_S)
        except Exception:  # noqa: BLE001 - gone is fine, silent is not
            return not frame.is_detached()
        return unseen.holds(str(text))

    return any(await asyncio.gather(*(one(f) for f in page.frames)))


__all__ = ["CODE", "LOGIN", "Give", "Login", "LoginRefused", "fill", "home_of", "shows"]
