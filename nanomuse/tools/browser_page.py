"""The page as real controls, for a person who has taken the browser over (docs/browser.md).

A picture of a page is no use to a screen reader. This module reads the page into a small tree
of headings, text, fields, buttons, links, choices and error messages, which a client draws with
its own controls, and carries out what the person does with one of them. It works on any
backend that can run JavaScript, and through the frames of a page where the backend can.

Two rules hold throughout. The value of a password, a one-time code or a card number is never
read out of the page: a client is told only whether the field is filled. And what a person
types goes into the page and nowhere else: not into a log line, an error or the model's notes.

Every element has a ref, ``<document>-<number>``. The document part is made up anew with each
loaded document, so a click meant for the page before never lands on the page after it, and an
element keeps its ref while it exists, so a client can keep the focus where it is.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from nanomuse.tools.browser_backends import BrowserBackend

#: nodes read from one page, all frames together
MAX_NODES = 1500

# What every script below shares: names, what counts as secret, and the refs. State lives in one
# property of the window that does not show up when a page lists them.
_LIB = r"""
  const KEY = '__puckPage';
  let S = window[KEY];
  if (!S) {
    const b = crypto.getRandomValues(new Uint8Array(9));
    S = {doc: 'd' + Array.from(b, x => x.toString(36).padStart(2, '0')).join(''), n: 0,
         ids: new WeakMap(), els: new Map(), secret: new WeakSet()};
    Object.defineProperty(window, KEY, {value: S});
  }
  const number = e => {
    let i = S.ids.get(e);
    if (!i) { i = ++S.n; S.ids.set(e, i); S.els.set(i, new WeakRef(e)); }
    return i;
  };
  const refOf = e => S.doc + '-' + number(e);
  const clean = s => String(s || '').replace(/\s+/g, ' ').trim();
  const attr = (e, a) => clean(e.getAttribute(a));
  const gone = e => {
    const d = getComputedStyle(e).display;
    return d === 'none' || (d !== 'contents' && e.checkVisibility && !e.checkVisibility());
  };
  const SKIP = new Set(['script', 'style', 'noscript', 'template', 'head', 'object', 'embed', 'source', 'track', 'param', 'datalist']);
  const kids = e => {
    if (e.shadowRoot) return Array.from(e.shadowRoot.childNodes);
    if (e.localName === 'slot') { const a = e.assignedNodes(); return a.length ? a : Array.from(e.childNodes); }
    return Array.from(e.childNodes);
  };
  // the words in an element, as a screen reader would join them
  const words = (e, deep = 0) => {
    if (!e || deep > 30) return '';
    if (e.nodeType === 3) return e.nodeValue;
    if (e.nodeType !== 1 || SKIP.has(e.localName)) return '';
    if (deep && (gone(e) || e.getAttribute('aria-hidden') === 'true')) return '';
    if (deep && attr(e, 'aria-label')) return ' ' + attr(e, 'aria-label') + ' ';
    if (e.localName === 'img') return ' ' + attr(e, 'alt') + ' ';
    if (e.localName === 'svg') { const t = e.querySelector('title'); return ' ' + (t ? t.textContent : '') + ' '; }
    if (/^(input|select|textarea)$/.test(e.localName)) return '';
    const inner = kids(e).map(c => words(c, deep + 1)).join('');
    return getComputedStyle(e).display.startsWith('inline') ? inner : ' ' + inner + ' ';
  };
  const byIds = (e, a) => clean((e.getAttribute(a) || '').split(/\s+/).filter(Boolean)
    .map(id => { const x = e.getRootNode().getElementById?.(id); return x ? words(x) || x.textContent : ''; }).join(' '));
  const labelText = e => clean(Array.from(e.labels || []).map(l => words(l)).join(' '));
  const typeOf = e => (e.localName === 'input' ? (e.type || 'text') : '').toLowerCase();
  const PRESS = new Set(['button', 'submit', 'reset', 'image']);
  // a field's name never comes from what was typed into it
  const fieldName = e => byIds(e, 'aria-labelledby') || attr(e, 'aria-label') || labelText(e)
    || attr(e, 'title') || attr(e, 'placeholder') || attr(e, 'aria-placeholder');
  const nameOf = e => {
    if (/^(input|select|textarea)$/.test(e.localName)) {
      if (PRESS.has(typeOf(e))) return byIds(e, 'aria-labelledby') || attr(e, 'aria-label') || clean(e.value) || attr(e, 'alt') || attr(e, 'title');
      return fieldName(e);
    }
    return byIds(e, 'aria-labelledby') || attr(e, 'aria-label') || clean(words(e)) || attr(e, 'title');
  };
  const isField = e => (e.localName === 'input' && !PRESS.has(typeOf(e))
      && !/^(checkbox|radio|hidden|file)$/.test(typeOf(e))) || e.localName === 'textarea' || e.isContentEditable;
  const CODE = /passwor|kennwor|passcode|passphrase|geheimzahl|\bpin\b|\btan\b|\botp\b|2fa|mfa|einmal|one.?time|verification|verifizierung|security.?code|sicherheits|best(ä|ae)tigungs|authenticat|cvv|cvc|card.?number|kartennummer|验证码|驗證碼|密码|密碼|認証|パスワード|暗証/i;
  const ANYCODE = /\bcode\b/i, NOCODE = /post|zip|plz|promo|coupon|gutschein|discount|rabatt|country|vorwahl|area/i;
  const isSecret = e => {
    if (S.secret.has(e)) return true;
    let yes = typeOf(e) === 'password' || /password|one-time-code|cc-(number|csc|exp)/.test(attr(e, 'autocomplete'));
    if (!yes && isField(e)) {
      const about = [fieldName(e), attr(e, 'name'), e.id, attr(e, 'placeholder')].join(' ').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[_-]/g, ' ');
      yes = CODE.test(about) || (ANYCODE.test(about) && !NOCODE.test(about)) || e.maxLength === 1;
    }
    // "show password" turns the field into plain text; it stays secret
    if (yes) S.secret.add(e);
    return yes;
  };
  const valueOf = e => e.isContentEditable ? e.innerText : e.value;
  const deepActive = () => { let a = document.activeElement; while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement; return a; };
"""

READ_JS = (
    "(max) => {"
    + _LIB
    + r"""
  let count = 0, cut = false;
  const visible = e => getComputedStyle(e).visibility === 'visible';
  const USE = 'a[href],button,input:not([type=hidden]),select,textarea,summary,iframe,[contenteditable=""],[contenteditable=true],[tabindex],[role=button],[role=link],[role=checkbox],[role=radio],[role=switch],[role=tab],[role=menuitem],[role=option],[role=textbox],[role=combobox]';
  const PRESSES = {button: 1, menuitem: 1, tab: 1, option: 1, treeitem: 1, slider: 1};
  const TICKS = {checkbox: 'checkbox', menuitemcheckbox: 'checkbox', switch: 'switch', radio: 'radio', menuitemradio: 'radio'};
  const LAND = {main: 'main', nav: 'navigation', aside: 'complementary', footer: 'contentinfo', header: 'banner', search: 'search', dialog: 'dialog'};
  const REGIONS = new Set(['main', 'navigation', 'complementary', 'contentinfo', 'banner', 'search', 'form', 'region', 'dialog', 'alertdialog']);
  const role = e => clean(e.getAttribute('role')).toLowerCase().split(' ')[0];
  const flag = (e, a) => { const v = e.getAttribute(a); return v === null || v === 'undefined' ? undefined : v === 'mixed' ? 'mixed' : v === 'true'; };
  const disabled = e => !!e.disabled || e.getAttribute('aria-disabled') === 'true' || (e.matches && e.matches(':disabled'));

  const add = (out, node) => {
    if (count >= max) { cut = true; return null; }
    count++; out.push(node); out.open = false; return node;
  };
  const text = (out, s, owner) => {
    if (!s) return;
    if (!clean(s)) { if (out.open) out[out.length - 1].text += ' '; return; }
    if (out.open) { const t = out[out.length - 1]; if (t.text.length < 4000) t.text += s; return; }
    if (add(out, {k: 'text', id: refOf(owner) + '.' + out.length, text: s})) out.open = true;
  };
  const tidy = out => {
    for (const n of out) if (n.k === 'text') n.text = clean(n.text);
    return out.filter(n => n.k !== 'text' || n.text);
  };
  const inside = (e, o) => { const list = []; for (const c of kids(e)) visit(c, list, o); return tidy(list); };
  const states = (e, node) => {
    if (disabled(e)) node.disabled = true;
    for (const [a, k] of [['aria-expanded', 'expanded'], ['aria-pressed', 'pressed'], ['aria-selected', 'selected']]) {
      const v = flag(e, a); if (v !== undefined) node[k] = v;
    }
    const cur = attr(e, 'aria-current'); if (cur && cur !== 'false') node.current = true;
    const d = byIds(e, 'aria-describedby') || attr(e, 'aria-description');
    if (d && d !== node.name) node.desc = d.slice(0, 500);
    return node;
  };
  const checks = (e, node) => {
    if (e.required || e.getAttribute('aria-required') === 'true') node.required = true;
    let bad = false; try { bad = e.matches(':user-invalid'); } catch (_) { /* an older engine */ }
    const said = attr(e, 'aria-invalid');
    if (bad || (said && said !== 'false')) {
      node.invalid = true;
      let m = byIds(e, 'aria-errormessage') || (bad ? clean(e.validationMessage) : '');
      // many pages put the error where the description goes
      if (!m && node.desc) { m = node.desc; delete node.desc; }
      if (m) node.error = m.slice(0, 500);
    }
    return node;
  };
  const purpose = e => {
    const a = attr(e, 'autocomplete').toLowerCase(), t = typeOf(e);
    if (/one-time-code/.test(a)) return 'code';
    if (/new-password/.test(a)) return 'new-password';
    if (t === 'password' || /current-password/.test(a)) return 'password';
    if (/\b(username|email)\b/.test(a)) return 'username';
    const about = [fieldName(e), attr(e, 'name'), e.id].join(' ');
    if (isSecret(e)) return /passwor|kennwor|密码|密碼|パスワード/i.test(about) ? 'password' : /cvv|cvc|card|karte/i.test(about) ? 'card' : 'code';
    if (t === 'email' || /user|benutzer|login|e-?mail|kundennummer|用户|ユーザ/i.test(about)) return 'username';
    return '';
  };
  const field = e => {
    const r = role(e), secret = isSecret(e), value = valueOf(e) || '';
    const node = checks(e, states(e, {k: 'field', id: refOf(e), name: fieldName(e) || (e.localName === 'input' || e.localName === 'textarea' ? '' : attr(e, 'data-placeholder')),
      type: e.localName === 'input' ? typeOf(e) : 'text', purpose: purpose(e), filled: value !== ''}));
    if (!node.name) node.hint = clean(attr(e, 'name') || e.id).slice(0, 40);
    if (secret) node.secret = true; else node.value = value.slice(0, 4000);
    if (e.localName !== 'input') node.lines = true;
    if (r === 'searchbox') node.type = 'search';
    if (e.readOnly || e.getAttribute('aria-readonly') === 'true') node.readonly = true;
    const ph = attr(e, 'placeholder'); if (ph && ph !== node.name) node.placeholder = ph;
    if (e.maxLength > 0) node.max = e.maxLength;
    for (const a of ['min', 'step', 'inputmode']) if (attr(e, a)) node[a] = attr(e, a);
    if (attr(e, 'max')) node.upto = attr(e, 'max');
    return node;
  };
  const tick = (e, kind) => {
    const c = e.localName === 'input' ? (e.indeterminate ? 'mixed' : e.checked) : (flag(e, 'aria-checked') || false);
    const node = checks(e, states(e, {k: kind, id: refOf(e), name: nameOf(e), checked: c}));
    if (kind === 'radio') {
      const g = e.localName === 'input' ? (e.name ? (e.form ? number(e.form) : 0) + '.' + e.name : '') : (e.closest('[role=radiogroup]') ? String(number(e.closest('[role=radiogroup]'))) : '');
      node.group = S.doc + '.' + (g || number(e));
    }
    return node;
  };
  // what a field says as its description or error is not read a second time beside it
  const told = new Set();
  const tell = (e, ids) => { for (const id of ids.split(/\s+/)) { const x = id && e.getRootNode().getElementById?.(id); if (x && !x.querySelector(USE)) told.add(x); } };
  for (const e of document.querySelectorAll('input:not([type=hidden]),select,textarea')) {
    if (gone(e) || !visible(e) || PRESS.has(typeOf(e))) continue;
    tell(e, attr(e, 'aria-describedby'));
    if (!/^(|false)$/.test(attr(e, 'aria-invalid'))) tell(e, attr(e, 'aria-errormessage'));
  }
  const linkHint = e => {
    try { const u = new URL(e.href); return decodeURIComponent(u.pathname.split('/').filter(Boolean).pop() || u.hostname).slice(0, 60); } catch (_) { return ''; }
  };
  const data = e => e.tHead || e.caption || e.querySelector('th');

  const visit = (c, out, o) => {
    if (c.nodeType === 3) { if (!o.mute && c.parentElement && (c.parentElement.localName === 'slot' || visible(c.parentElement))) text(out, c.nodeValue, c.parentElement); return; }
    if (c.nodeType !== 1 || SKIP.has(c.localName) || o.skip === c || told.has(c)) return;
    const tag = c.localName, r = role(c);
    if (tag === 'br' || tag === 'hr') { out.open = false; return; }
    if (c.getAttribute('aria-hidden') === 'true' || c.inert || gone(c)) return;
    if (tag === 'input' && typeOf(c) === 'hidden') return;
    const block = !getComputedStyle(c).display.startsWith('inline');
    if (block) out.open = false;
    element(c, out, o, tag, r);
    if (block) out.open = false;
  };
  const element = (c, out, o, tag, r) => {
    const seen = visible(c);
    if (tag === 'label') {
      const f = c.control;
      if (f) {
        // a drawn check box: the real one is not on the screen, its label is
        if (gone(f) && /^(checkbox|radio)$/.test(typeOf(f))) { if (seen) add(out, tick(f, typeOf(f))); return void walk(c, out, {...o, mute: true, skip: f}); }
        // the words are the control's name already; what else is in there stays
        if (!gone(f)) return void walk(c, out, {...o, mute: true});
      }
    }
    if (seen) {
      if (tag === 'select') {
        const list = Array.from(c.options).slice(0, 500);
        const node = checks(c, states(c, {k: 'select', id: refOf(c), name: fieldName(c), multiple: c.multiple,
          options: list.map((x, i) => ({v: i, label: clean(x.label || x.text), selected: x.selected, disabled: x.disabled || undefined, group: x.parentElement.localName === 'optgroup' ? clean(x.parentElement.label) : undefined}))}));
        if (!node.name) node.hint = clean(attr(c, 'name') || c.id).slice(0, 40);
        return void add(out, node);
      }
      if (tag === 'input' && typeOf(c) === 'file') return void add(out, states(c, {k: 'file', id: refOf(c), name: fieldName(c)}));
      const ticking = tag === 'input' && /^(checkbox|radio)$/.test(typeOf(c)) ? (r === 'switch' ? 'switch' : typeOf(c)) : tag !== 'input' && TICKS[r];
      if (ticking) return void add(out, tick(c, ticking));
      if (isField(c) && !(c.isContentEditable && c.parentElement && c.parentElement.isContentEditable)) return void add(out, field(c));
      const heading = /^h[1-6]$/.test(tag) ? +tag[1] : r === 'heading' ? +(attr(c, 'aria-level') || 2) : 0;
      const linked = (tag === 'a' && c.hasAttribute('href') && (!r || r === 'link')) || (tag !== 'a' && r === 'link');
      if (heading && !linked) { const items = inside(c, o); if (items.length) add(out, {k: 'heading', id: refOf(c), level: Math.min(Math.max(heading, 1), 6), items}); return; }
      if (linked) {
        const node = states(c, {k: 'link', id: refOf(c), name: nameOf(c).slice(0, 500)});
        if (!node.name) node.hint = linkHint(c);
        const h = c.querySelector('h1,h2,h3,h4,h5,h6');
        return void add(out, h ? {k: 'heading', id: node.id + 'h', level: +h.localName[1], items: [node]} : node);
      }
      if (tag === 'button' || tag === 'summary' || PRESSES[r] || (tag === 'input' && PRESS.has(typeOf(c))) || r === 'combobox') {
        const node = states(c, {k: 'button', id: refOf(c), name: nameOf(c).slice(0, 500)});
        if (tag === 'summary' && c.parentElement.localName === 'details') node.expanded = c.parentElement.open;
        if (r === 'combobox' && byIds(c, 'aria-labelledby') + attr(c, 'aria-label')) node.value = clean(words(c)).slice(0, 200);
        if (r === 'slider') node.value = attr(c, 'aria-valuetext') || attr(c, 'aria-valuenow');
        if (!node.name) node.hint = clean(attr(c, 'name') || c.id).slice(0, 40);
        return void add(out, node);
      }
      if (tag === 'img' || r === 'img' || tag === 'canvas' || tag === 'svg' || tag === 'video') {
        const n = tag === 'svg' && r !== 'img' ? '' : attr(c, 'aria-label') || byIds(c, 'aria-labelledby') || attr(c, 'alt') || attr(c, 'title');
        const b = c.getBoundingClientRect();
        // a picture without a description is worth a word only when it is big enough to matter
        if (n || (tag !== 'svg' && c.getAttribute('alt') === null && b.width >= 100 && b.height >= 40)) add(out, {k: 'image', id: refOf(c), name: n});
        if (tag !== 'canvas' || !c.children.length) return;
      }
      if (tag === 'iframe' || tag === 'frame') {
        const b = c.getBoundingClientRect();
        if (b.width > 10 && b.height > 10) add(out, {k: 'frame', id: refOf(c), name: attr(c, 'title') || attr(c, 'aria-label'), items: []});
        return;
      }
      if (r === 'alert' || r === 'status' || c.getAttribute('aria-live') === 'assertive') {
        const items = inside(c, o); if (items.length) add(out, {k: r === 'status' ? 'status' : 'alert', id: refOf(c), items}); return;
      }
      if (tag === 'table' && r !== 'presentation' && r !== 'none' && data(c) && !c.querySelector('table')) {
        const rows = Array.from(c.rows).filter(x => !gone(x)).map(row => ({id: refOf(row), cells: Array.from(row.cells).filter(x => !gone(x)).map(x => ({id: refOf(x), head: x.localName === 'th', items: inside(x, o)}))}));
        return void add(out, {k: 'table', id: refOf(c), name: c.caption ? clean(words(c.caption)) : attr(c, 'aria-label'), rows});
      }
      const pointer = getComputedStyle(c).cursor === 'pointer' && !(c.parentElement && getComputedStyle(c.parentElement).cursor === 'pointer');
      if ((c.hasAttribute('onclick') || pointer || (c.hasAttribute('tabindex') && c.tabIndex >= 0 && !r)) && tag !== 'label' && tag !== 'body' && tag !== 'html' && !c.querySelector(USE)) {
        const n = nameOf(c);
        // it acts like a button though the page does not say so; a whole article is no button
        if (n && n.length <= 200) return void add(out, states(c, {k: 'button', id: refOf(c), name: n}));
      }
    }
    if ((tag === 'ul' || tag === 'ol' || r === 'list') && r !== 'presentation' && r !== 'none') {
      const items = kids(c).filter(x => x.nodeType === 1 && !gone(x) && x.getAttribute('aria-hidden') !== 'true')
        .map(x => ({id: refOf(x), items: x.localName === 'li' || role(x) === 'listitem' ? inside(x, o) : (() => { const l = []; visit(x, l, o); return tidy(l); })()})).filter(x => x.items.length);
      if (items.length) add(out, {k: 'list', id: refOf(c), ordered: tag === 'ol', rows: items});
      return;
    }
    if (tag === 'fieldset' || r === 'group' || r === 'radiogroup') {
      const legend = tag === 'fieldset' ? Array.from(c.children).find(x => x.localName === 'legend') : null;
      const n = byIds(c, 'aria-labelledby') || attr(c, 'aria-label') || (legend ? clean(words(legend)) : '');
      if (n) { const items = inside(c, {...o, skip: legend}); if (items.length) add(out, states(c, {k: 'group', id: refOf(c), name: n, items})); return; }
    }
    let land = r ? (REGIONS.has(r) ? r : '') : LAND[tag] || '';
    if ((tag === 'header' || tag === 'footer') && !r && c.closest('article,section,main,nav,aside')) land = '';
    const named = byIds(c, 'aria-labelledby') || attr(c, 'aria-label');
    if (!r && named && (tag === 'form' || tag === 'section')) land = tag === 'form' ? 'form' : 'region';
    if ((land === 'form' || land === 'region') && !named) land = '';
    if (land) { const items = inside(c, o); if (items.length) add(out, {k: 'region', id: refOf(c), role: land, name: named, items}); return; }
    walk(c, out, o);
  };
  const walk = (e, out, o) => { for (const c of kids(e)) visit(c, out, o); };

  const top = [];
  let items = [];
  if (document.body) {
    // an open dialog comes first: the rest of the page waits behind it
    let modal = null;
    try { modal = Array.from(document.querySelectorAll('dialog:modal,[aria-modal=true]')).filter(e => !gone(e) && visible(e)).pop() || null; } catch (_) { /* an older engine */ }
    if (modal) visit(modal, top, {});
    walk(document.body, top, {skip: modal});
    items = tidy(top);
  }
  // refs of what the page threw away
  for (const [i, w] of S.els) if (!w.deref()) S.els.delete(i);
  return {doc: S.doc, title: clean(document.title), lang: attr(document.documentElement, 'lang'), items, cut};
}
"""
)

#: which document a frame shows; empty before it was read
DOC_JS = "() => (window.__puckPage || {}).doc || ''"
#: the number an element of the page was given, for matching frames to their place
NUMBER_JS = "(e) => { const S = window.__puckPage; const i = S && S.ids.get(e); return i ? S.doc + '-' + i : ''; }"

_FIND = r"""
  const S = window.__puckPage;
  if (!S || S.doc !== a.doc) return null;
  const w = S.els.get(a.n), e = w && w.deref();
  if (!e || !e.isConnected) return null;
"""
#: the element to press for a ref: a drawn check box is pressed by its label
PICK_JS = (
    "(a) => {"
    + _FIND
    + r"""
  if (getComputedStyle(e).display === 'none' && e.labels && e.labels[0]) return e.labels[0];
  return e;
}"""
)
#: the same, as a point in the window; null when something else covers it
POINT_JS = (
    "(a) => { const e = ("
    + PICK_JS
    + r""")(a);
  if (!e) return null;
  e.scrollIntoView({block: 'center', inline: 'center'});
  const r = e.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
  const hit = e.getRootNode().elementFromPoint(x, y);
  return {x, y, free: !!hit && (e.contains(hit) || hit.contains(e))};
}"""
)
PRESS_JS = (
    "(a) => { const e = (" + PICK_JS + ")(a); if (!e) return false; e.click(); return true; }"
)
FOCUS_JS = "(a) => {" + _FIND + " e.focus(); return true; }"

#: writes one value the way frameworks notice. ``origin``: write only when the document still
#: belongs to it, checked in the same step as the writing
WRITE_JS = (
    "(a) => {"
    + _FIND
    + r"""
  if (a.origin && location.origin !== a.origin) return {origin: true};
  if (e.disabled || e.readOnly) return {locked: true};
  e.scrollIntoView({block: 'center', inline: 'center'});
  e.focus();
  if (e.isContentEditable) {
    document.execCommand('selectAll', false, null);
    document.execCommand(a.value ? 'insertText' : 'delete', false, a.value);
  } else {
    // a row of one-letter boxes: the page itself spreads what is typed
    if (e.maxLength > 0 && a.value.length > e.maxLength) return {spread: true};
    const proto = e.localName === 'textarea' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(e, a.value);
    e.dispatchEvent(new InputEvent('input', {bubbles: true, composed: true, inputType: 'insertText'}));
    e.dispatchEvent(new Event('change', {bubbles: true}));
  }
  if (!a.stay) e.blur();
  return {ok: true};
}"""
)
CHOOSE_JS = (
    "(a) => {"
    + _FIND
    + r"""
  if (e.localName !== 'select' || e.disabled) return false;
  Array.from(e.options).forEach((x, i) => { const on = a.values.includes(i); if (x.selected !== on) x.selected = on; });
  e.dispatchEvent(new Event('input', {bubbles: true}));
  e.dispatchEvent(new Event('change', {bubbles: true}));
  return true;
}"""
)
#: whether this field takes a password or a code
SECRET_JS = (
    "(a) => {"
    + _LIB
    + r"""
  const w = S.doc === a.doc && S.els.get(a.n), e = w && w.deref();
  return !!e && isField(e) && isSecret(e);
}"""
)
#: whether the field that has the focus takes a password or a code
SECRET_FOCUS_JS = (
    "() => {" + _LIB + " const e = deepActive(); return !!e && isField(e) && isSecret(e); }"
)

#: the agent's own numbered list: a field is known by its name, and a secret one never shows
#: what is in it
ANNOTATE_JS = (
    "(maxElements) => {"
    + _LIB
    + r"""
  const sel = 'a[href], button, input, textarea, select, summary, [role=button], [role=link], [role=tab], [role=menuitem], [onclick], [contenteditable=true]';
  document.querySelectorAll('[data-om-idx]').forEach(e => e.removeAttribute('data-om-idx'));
  const visible = (e) => {
    const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  const els = Array.from(document.querySelectorAll(sel)).filter(visible).slice(0, maxElements);
  return els.map((e, i) => {
    e.setAttribute('data-om-idx', String(i));
    const f = isField(e), secret = f && isSecret(e);
    const text = (f ? fieldName(e) || attr(e, 'name') : clean(e.innerText) || nameOf(e) || attr(e, 'name')).slice(0, 800);
    const out = { i, tag: e.tagName.toLowerCase(), type: e.getAttribute('type') || '', text, href: (e.getAttribute('href') || '').slice(0, 800) };
    if (f) { out.filled = !!valueOf(e); if (!secret) out.value = clean(valueOf(e)).slice(0, 800); }
    return out;
  });
}
"""
)
LABEL_JS = (
    "(i) => {"
    + _LIB
    + r"""
  const e = document.querySelector('[data-om-idx="' + i + '"]');
  return !e ? '' : isField(e) ? fieldName(e) || attr(e, 'name') : clean(e.innerText) || nameOf(e);
}
"""
)

#: what pressing an element does, for the Sentinel: its words, where a link leads, and the form it
#: would send off. ``i`` is null for whatever has the focus. Nothing somebody typed is in it.
FACTS_JS = (
    "(i) => {"
    + _LIB
    + r"""
  let e = i === null ? document.activeElement : document.querySelector('[data-om-idx="' + i + '"]');
  if (!e || e === document.body) return null;
  const type = typeOf(e), field = isField(e);
  const inner = field ? null : e.closest('a[href], button, [role=button], label') || e;
  if (inner) e = inner;
  const form = e.form || e.closest('form');
  const press = !field && (e.localName === 'button' ? typeOf(e) !== 'button' && typeOf(e) !== 'reset' : /^(submit|image)$/.test(type));
  const said = field ? [fieldName(e), attr(e, 'name'), attr(e, 'role'), attr(e, 'enterkeyhint')].join(' ') : nameOf(e);
  const send = form && form.querySelector('button:not([type=button i]):not([type=reset i]), input[type=submit i], input[type=image i]');
  // where it stands: its section of the page, up to a form, a dialog or the main part
  const CARD = 'input[autocomplete^="cc-" i], input[name*="cardnumber" i], input[id*="cardnumber" i], input[name*="card_number" i], input[name*="cvc" i], input[name*="cvv" i], input[id*="cvc" i], input[id*="cvv" i], input[name*="iban" i], input[id*="iban" i], iframe[src*="stripe" i], iframe[src*="adyen" i], iframe[src*="braintree" i], iframe[title*="card number" i], iframe[title*="kartennummer" i]';
  const box = e.closest('dialog, [role=dialog], [role=alertdialog], [aria-modal=true]');
  let near = e, around = '';
  for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) {
    const t = clean(p.innerText);
    if (t.length > 8000) break;
    near = p; around = t;
    if (p === box || p.localName === 'main' || attr(p, 'role') === 'main') break;
  }
  let small = e;
  while (small.parentElement && clean(small.innerText).length < 60) small = small.parentElement;
  const cookies = small !== document.body && /cookie/i.test(clean(small.innerText).slice(0, 2000));
  const choice = /^(radio|checkbox)$/.test(type) || /^(radio|checkbox|tab|switch|option)$/.test(attr(e, 'role'))
    || (e.localName === 'label' && !!e.control && /^(radio|checkbox)$/.test(typeOf(e.control)));
  const seen = !cookies && !choice;
  return {
    around: seen ? around : '', place: seen && !box ? location.pathname + ' ' + document.title.slice(0, 200) : '',
    pays: seen && Array.from((box || document).querySelectorAll(CARD)).some(x => !gone(x)),
    name: (said || '').slice(0, 160), field, press: !!(press && form),
    link: !field && e.localName === 'a' && /^https?:/.test(e.href || '') && !/^#/.test(attr(e, 'href')) && !e.getAttribute('onclick') && attr(e, 'role') !== 'button',
    search: type === 'search' || !!e.closest('[role=search], search')
      || /search|such|query|find|搜|查找|検索|^(q|s)$/i.test(field ? [attr(e, 'name'), attr(e, 'role'), fieldName(e), attr(e, 'enterkeyhint')].join(' ') : ''),
    post: !!form && (form.getAttribute('method') || '').toLowerCase() === 'post',
    login: !!form && !!form.querySelector('input[type=password i]'),
    lines: e.localName === 'textarea' || (field && e.isContentEditable),
    sends: send ? nameOf(send).slice(0, 160) : '',
    form: !!form,
  };
}
"""
)

#: fields a picture can show something in; an empty one with a placeholder is left alone
FILLED = (
    "input"
    + "".join(
        f':not([type="{kind}" i])'
        for kind in "button submit reset image checkbox radio file range color hidden".split()
    )
    + ":not(:placeholder-shown), textarea:not(:placeholder-shown), select, "
    '[contenteditable]:not([contenteditable="false" i])'
)
#: covers those fields for one picture, where the backend cannot do it: with frames, whose
#: inside is out of reach from here. Answers how many covers it put up
COVER_JS = (
    "(sel) => {"
    + r"""
  let n = 0;
  const all = root => { let out = Array.from(root.querySelectorAll(sel + ', iframe')); for (const e of root.querySelectorAll('*')) if (e.shadowRoot) out = out.concat(all(e.shadowRoot)); return out; };
  for (const e of all(document)) {
    const r = e.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    const d = document.createElement('div');
    d.setAttribute('data-puck-cover', '');
    d.style.cssText = `all:initial;position:fixed;left:${r.left}px;top:${r.top}px;width:${r.width}px;height:${r.height}px;background:#777;z-index:2147483647;pointer-events:none`;
    document.documentElement.appendChild(d); n++;
  }
  return n;
}"""
)
UNCOVER_JS = "() => document.querySelectorAll('[data-puck-cover]').forEach(e => e.remove())"

#: the words of the page; with ``true`` without what stands in its editable parts
TEXT_JS = """(without) => {
  if (!document.body) return '';
  const parts = without ? Array.from(document.querySelectorAll('[contenteditable]')).filter(e => e.isContentEditable) : [];
  const old = parts.map(e => e.getAttribute('style'));
  parts.forEach(e => e.style.setProperty('visibility', 'hidden', 'important'));
  try { return document.body.innerText; }
  finally { parts.forEach((e, i) => old[i] === null ? e.removeAttribute('style') : e.setAttribute('style', old[i])); }
}"""

KEYS = frozenset(
    "Enter Tab Shift+Tab Escape Space Backspace ArrowUp ArrowDown ArrowLeft ArrowRight PageUp "
    "PageDown Home End".split()
)
_REF = re.compile(r"(d[0-9a-z]{18})-(\d{1,9})")
GONE = "That part of the page is gone. Here is the page as it is now."


class PageChanged(LookupError):
    """The element a person used is no longer there."""

    def __init__(self) -> None:
        super().__init__(GONE)


def parse_ref(ref: object) -> tuple[str, int]:
    match = _REF.fullmatch(str(ref or ""))
    if match is None:
        raise ValueError("that is no element of the page")
    return match[1], int(match[2])


async def read(backend: BrowserBackend) -> dict[str, Any]:
    """The page and its frames as one tree."""
    results = await backend.evaluate_frames(READ_JS, MAX_NODES)
    page = next((r for ref, r in results if not ref), None) or {}
    frames = {ref: r for ref, r in results if ref and isinstance(r, dict)}

    def fill(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for node in items:
            if node.get("k") == "frame":
                inner = frames.pop(node["id"], None)
                node["items"] = fill(inner["items"]) if inner else []
                if not node["items"]:
                    continue  # an empty frame, most often an advertisement
            elif "items" in node:
                node["items"] = fill(node["items"])
            for row in node.get("rows") or ():
                for cell in row.get("cells") or (row,):
                    cell["items"] = fill(cell["items"])
            out.append(node)
        return out

    return {
        "url": await backend.url(),
        "title": str(page.get("title") or ""),
        "lang": str(page.get("lang") or ""),
        "doc": str(page.get("doc") or ""),
        "cut": bool(page.get("cut")) or any(r.get("cut") for r in frames.values()),
        "items": fill(list(page.get("items") or [])),
        "said": backend.take_dialogs(),
    }


async def write(
    backend: BrowserBackend, ref: str, value: str, *, enter: bool = False, origin: str = ""
) -> None:
    """Put ``value`` into a field. Errors say what went wrong and never what was typed."""
    doc, n = parse_ref(ref)
    arg = {"doc": doc, "n": n, "value": value, "stay": enter, "origin": origin}
    try:
        done = await backend.evaluate_doc(doc, WRITE_JS, arg)
    except Exception:  # noqa: BLE001 - its text could quote the value
        raise RuntimeError("the page did not take the text") from None
    if done is None:
        raise PageChanged()
    if done.get("origin"):
        raise PermissionError("the page is no longer the site these details are for")
    if done.get("locked"):
        raise ValueError("this field cannot be changed")
    if done.get("spread"):
        try:
            await backend.type_text(value)
        except Exception:  # noqa: BLE001 - the same
            raise RuntimeError("the page did not take the text") from None
    if enter:
        await backend.press("Enter")


async def press(backend: BrowserBackend, ref: str) -> None:
    """Click an element."""
    doc, n = parse_ref(ref)
    if not await backend.click_doc(doc, {"doc": doc, "n": n}):
        raise PageChanged()


async def choose(backend: BrowserBackend, ref: str, values: list[int]) -> None:
    """Select options of a list by their place in it."""
    doc, n = parse_ref(ref)
    done = await backend.evaluate_doc(doc, CHOOSE_JS, {"doc": doc, "n": n, "values": values})
    if done is None:
        raise PageChanged()
    if not done:
        raise ValueError("this list cannot be changed")


async def key(backend: BrowserBackend, name: str, ref: str = "") -> None:
    """Press a key on the page, in ``ref`` when one is given."""
    if name not in KEYS:
        raise ValueError("that key is not offered here")
    if ref:
        doc, n = parse_ref(ref)
        if not await backend.evaluate_doc(doc, FOCUS_JS, {"doc": doc, "n": n}):
            raise PageChanged()
    await backend.press(name)
