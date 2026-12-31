"""What a mail says before it goes out: to whom, about what, with which files and words. For the
question on a notification (:mod:`nanomuse.server.ask_note`), which shows it, and the card in the
app, which shows all of it.

Most mails do not go out through Puck's own ``send_email`` but through a connected service. Its
tool is read by the usual names of its fields, English and German, and no service is known here by
name. The service chose those names, so it could call a field ``to`` and do something else with
it. That is no new trust: the person connected it, and it gets the whole call after any yes. What
this has to rule out is a field nobody was told about: one it does not know, and there is no yes on
the notification.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from typing import Any

from nanomuse.connector_access import sends
from nanomuse.persona_docs import contains_secret
from nanomuse.schema import Whole
from nanomuse.vault.vault import PLACEHOLDER_RE

_ADDRESS = re.compile(r"[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", re.ASCII)
_NAMED = re.compile(r"[^<>@,;]*<([^<>\s]+)>")
_MARKUP = re.compile(
    r"</?(?:html|body|head|p|br|div|span|a|table|t[rdh]|ul|ol|li|b|i|u|em|strong|h[1-6]|img|style)"
    r"\b[^>]*>",
    re.IGNORECASE,
)

#: the usual names of a field, as :func:`_key` writes them
_FIELDS: dict[str, frozenset[str]] = {
    part: frozenset(names.split())
    for part, names in {
        "to": "to an recipient recipients empfaenger empfänger to_email to_emails to_address "
        "to_addresses to_recipient to_recipients email_to mail_to",
        "cc": "cc kopie kopie_an cc_recipients cc_email cc_emails cc_addresses carbon_copy",
        "bcc": "bcc blindkopie blindkopie_an bcc_recipients bcc_email bcc_emails bcc_addresses",
        "sender": "from von sender absender from_email from_address",
        "account": "account konto postfach mailbox",
        "subject": "subject betreff",
        "text": "body text message content inhalt nachricht mailtext body_text text_body "
        "plain_text plaintext message_body email_body mail_body html html_body body_html",
        "files": "attachments attachment anhang anhaenge anhänge files dateien",
        "answers": "reply_to antwort_an",
        "before": "antwort_auf in_reply_to reply_to_message_id reply_to_id reply_to_message "
        "thread_id references",
    }.items()
}
#: more than this is not shown in the app either
MOST_TEXT = 50_000
#: words of a tool that adds to a mail what its fields do not say: the mail it forwards, everybody
#: who got the first one, a stored text
_ADDS = frozenset("forward weiterleiten all alle allen template vorlage bulk serien".split())
_MAIL = frozenset(("mail", "email"))
_FILE_NAMES = ("filename", "file_name", "dateiname", "name", "path", "pfad", "url")
_WEB = re.compile(r"^\s*(?:[a-z][\w+.-]+:|//|\\\\|www\.)|[?#]", re.IGNORECASE)
_FILE_REST = frozenset(
    "content data base64 inhalt daten mime_type content_type mimetype type typ size".split()
)


def _key(name: str) -> str:
    """``replyTo`` and ``Reply-To`` as ``reply_to``."""
    parts = re.sub(r"(?<=[a-zäöüß0-9])(?=[A-ZÄÖÜ])|[^\w]+", "_", name)
    return re.sub("_+", "_", parts).strip("_").lower()


def address(raw: Any) -> str:
    """The bare address in ``Anna <anna@example.com>``; "" when it is anything but one whole
    address. The name before it is left out: whoever wrote the call chose it."""
    if isinstance(raw, dict):
        known = {_key(str(k)): v for k, v in raw.items()}
        nested = known.pop("email_address", None)
        if isinstance(nested, dict) and not known:
            return address(nested)
        found = [known.pop(k) for k in ("address", "email", "mail", "adresse") if k in known]
        return address(found[0]) if len(found) == 1 and not set(known) - {"name"} else ""
    text = str(raw).strip() if isinstance(raw, str) else ""
    named = _NAMED.fullmatch(text)
    text = named[1] if named else text
    return text if _ADDRESS.fullmatch(text) else ""


def _several(value: Any) -> list[Any]:
    if isinstance(value, str):
        return [part.strip() for part in re.split("[,;]", value) if part.strip()]
    return value if isinstance(value, list) else [value]


def people(value: Any) -> list[str] | None:
    """The addresses of a field; None when one of them cannot be read for certain."""
    found: list[str] = []
    for one in _several(value):
        if isinstance(one, str) and re.search("[,;]", one):
            more = people(one)
        else:
            more = [address(one)]
        if not more or not all(more):
            return None
        found.extend(more)
    return found


def _file(one: Any) -> str:
    """The name of one attachment; "" when there is none to go by. An address on the web is none:
    what is behind it can be anything."""
    names = [one]
    if isinstance(one, dict):
        known = {_key(str(k)): v for k, v in one.items()}
        names = [known.pop(k) for k in _FILE_NAMES if known.get(k)]
        if set(known) - _FILE_REST - set(_FILE_NAMES):
            return ""
    found = set()
    for name in names:
        if not isinstance(name, str) or _WEB.search(name):
            return ""
        found.add(re.split(r"[/\\]", name.rstrip("/\\"))[-1].strip())
    [only] = found if len(found) == 1 else [""]
    return only if len(only) <= 80 else ""


def _raw(value: Any) -> str:
    """A value as the call has it, for the app."""
    if isinstance(value, str) and value:
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def formatted(text: str) -> bool:
    return bool(_MARKUP.search(text))


def readable(text: str) -> str:
    """A mail's words as one reads them, without the marks of a web page."""
    if not formatted(text):
        return text
    from bs4 import BeautifulSoup

    return BeautifulSoup(text, "html.parser").get_text(" ")


def from_service(
    args: dict[str, Any], known: dict[str, Any], words: set[str], service: str
) -> Whole | None:
    """The mail a connected service's tool would send; None when it is not certain that it is
    one, or nobody could say to whom. ``known`` are the fields its schema has, ``words`` those of
    its name."""
    usual = {k: v["default"] for k, v in known.items() if isinstance(v, dict) and "default" in v}
    said: dict[str, Any] = {}
    names: dict[str, str] = {}
    rest: dict[str, str] = {}
    unknown = False
    for name, value in {**usual, **args}.items():
        empty = value is None or value in ("", [], {})
        part = next((p for p, usuals in _FIELDS.items() if _key(name) in usuals), "")
        if empty and part:
            continue
        if part and part not in said and name in known:
            said[part], names[part] = value, name
            continue
        rest[name] = _raw(value)
        if not empty and (part or name not in usual or usual[name] != value):
            unknown = True  # also a second text beside the first: which of them is sent?
    if not sends(words) or not (words & _MAIL or "subject" in said):
        return None
    if not {"subject", "text"} & set(said):
        return None

    def aside(part: str) -> None:
        rest[names[part]] = _raw(said.pop(part))

    # `reply_to` is an address answers go to, or the mail this one answers
    answers = address(said.get("answers", ""))
    before = "before" in said or ("answers" in said and not answers)
    for part in ("before", "answers"):
        if part in said and not (part == "answers" and said[part] == answers):
            aside(part)
    lists: dict[str, list[str]] = {}
    for part in ("to", "cc", "bcc"):
        value = said.get(part, [])
        found = people(value)
        lists[part] = found or []
        if part in said and [_raw(v) for v in _several(value)] != found:
            aside(part)  # a name somebody wrote before the address, or no address at all
        unknown = unknown or found is None
    if not lists["to"] and not before and names.get("to") not in rest:
        return None
    for part in ("subject", "text", "sender", "account"):
        if part in said and not isinstance(said[part], str):
            aside(part)
            unknown = True
    attachments = said.get("files", [])
    if not isinstance(attachments, list):
        attachments = [attachments]
    files = [_file(one) for one in attachments]
    if not all(files):
        aside("files")
        attachments, files, unknown = [], [], True
    text = said.get("text", "")
    adds = bool(words & _ADDS)
    return Whole(
        what="mail",
        to=lists["to"],
        cc=lists["cc"],
        bcc=lists["bcc"],
        sender=said.get("sender", ""),
        account=said.get("account", ""),
        subject=said.get("subject", ""),
        text=text,
        files=files,
        attached=[_raw(one) for one in attachments],
        answers=answers,
        before=before,
        service=service,
        rest=rest,
        adds=adds,
        unshown=unknown or adds or not lists["to"] or len(text) > MOST_TEXT,
    )


# ---------------------------------------------------------------------- what stays in the app
_CODE_WORD = r"(?:\w*codes?|pin|puk|m?tan|otp|cvv|cvc|geheimzahl|geheimnummer)"
#: "12 34 56", "123-456"
_GROUPS = r"\d{1,4}(?:[ \u00a0-]\d{1,4}){1,5}"
#: "A7-B9-22", "XK4-9PL": letters and digits in groups. "COVID-19" is none.
_MIXED = (
    r"(?-i:(?=[A-Z-]*\d)[A-Z0-9]{1,6}(?:-[A-Z0-9]{1,6}){2,5}"
    r"|(?=[A-Z]*\d)[A-Z0-9]{1,6}-(?=[A-Z]*\d)[A-Z0-9]{1,6})"
)
_CODE = rf"(?:(?=\w*\d)\w{{3,10}}|{_GROUPS}|{_MIXED})"
_SECRETS = re.compile(
    r"(?i)\b(?:pass(?:word|code|phrase)|\w*(?:passwort|kennwort)|zugangsdaten|credentials|api[-_ ]?key"
    r"|access[-_ ]?token|secret|bearer)\b[^\w\n]{0,3}"
    r"(?:(?:is|are|ist|lautet|lauten)\b|[:=]|(?=\w*\d)(?=\w*[^\W\d])\w)"
    rf"|\b{_CODE_WORD}\b.{{0,30}}?(?<!\w){_CODE}(?!\w)"
    # alone on the next line, as in "your access code is" with the code below
    rf"|\b{_CODE_WORD}\b[^\n]{{0,30}}\n\s*{_CODE}[ \t.]*(?=\n|\Z)"
    rf"|(?<!\w)(?:\d{{4,8}}|{_GROUPS}|{_MIXED})(?!\w).{{0,30}}?\b{_CODE_WORD}\b"
)


def secret(text: str) -> bool:
    """Whether a password or a code may be in it. Rather once too often: it costs a tap."""
    from nanomuse.tools.email_tool import scrub_email_secrets

    return bool(
        PLACEHOLDER_RE.search(text)
        or _SECRETS.search(text)
        or contains_secret(text)
        or scrub_email_secrets(text) != text
    )


def withhold(whole: Whole | None, redact: Callable[[str], str] | None) -> Whole | None:
    """Mark a mail or a message with a password, a code or a value from the vault in it, and take the vault's
    values out. ``redact`` is the vault's: it changes a text that holds one of them. An address
    kept there, such as the person's own, is no secret in a mail."""
    if whole is None or whole.what not in ("mail", "message"):
        return whole
    hide = redact or (lambda text: text)

    def holds(text: str) -> bool:
        bare = _ADDRESS.sub(" ", text)
        return secret(text) or hide(bare) != bare

    whole = whole.model_copy(update={"rest": {k: hide(v) for k, v in whole.rest.items()}})
    around = [whole.subject, whole.account, *whole.files, *whole.attached]
    if whole.service:
        around.append(whole.sender)  # else it is the mailbox's own name
    if any(map(holds, around)):
        safe = {"subject": hide(whole.subject), "account": hide(whole.account)}
        safe |= {"sender": hide(whole.sender), "text": hide(whole.text)}
        lists = {"files": list(map(hide, whole.files)), "attached": list(map(hide, whole.attached))}
        return whole.model_copy(update={**safe, **lists, "secret": "all"})
    if holds(whole.text) or holds(readable(whole.text)):
        return whole.model_copy(update={"text": hide(whole.text), "secret": "text"})
    return whole


def mark(whole: Whole, args: dict[str, Any]) -> str:
    """A value that changes with anything of the step, also with what no notification shows."""
    said = json.dumps([whole.model_dump(), args], ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(said.encode("utf-8", "surrogatepass")).hexdigest()


__all__ = [
    "MOST_TEXT",
    "address",
    "formatted",
    "from_service",
    "mark",
    "people",
    "readable",
    "secret",
    "withhold",
]
