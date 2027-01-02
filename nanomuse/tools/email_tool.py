"""Email connector (IMAP read / SMTP send).

Credentials are never in the model's context: the connector's configuration
holds ``{{vault:...}}`` placeholders that are resolved from the encrypted vault
at execution time. Incoming mail is scrubbed of one-time passcodes and
password-reset links before the model reads it (as Muse's email connector does).
"""

from __future__ import annotations

import asyncio
import email
import email.utils
import imaplib
import re
import smtplib
from email.header import decode_header, make_header
from email.message import EmailMessage
from typing import Any

from nanomuse.config import EmailSettings, MailboxSettings
from nanomuse.contacts import ContactBook
from nanomuse.mail_step import address
from nanomuse.permissions import Kind
from nanomuse.schema import RiskLevel, ToolResult, Whole
from nanomuse.tools.base import BaseTool, CallAssessment, int_arg
from nanomuse.vault import CredentialVault

_OTP_RE = re.compile(
    r"(?i)(verification code|verify code|security code|one[- ]time (?:code|password)|otp|passcode|"
    r"confirmation code|auth(?:entication)? code|sicherheitscode|bestätigungscode|verifizierungscode|"
    r"einmal(?:code|passwort|kennwort)|anmeldecode|验证码|校验码|动态码|驗證碼)"
    r"(.{0,40}?)(?<![0-9A-Za-z])([0-9]{4,8}|(?=[A-Z]*[0-9])[A-Z0-9]{6,8})(?![0-9A-Za-z])"
)
# The same words with the digits on a line of their own, as most of these mails set them.
_OTP_BELOW_RE = re.compile(
    r"(?i)(\bcode|passcode|\botp\b|(?:sicherheits|bestätigungs|verifizierungs|anmelde|einmal)code|"
    r"einmal(?:passwort|kennwort)|验证码|校验码|动态码|驗證碼)"
    r"([^0-9]{0,80}?\n\s*)([0-9]{3,4}[ -]?[0-9]{1,4})(?=\s*(?:\n|$))"
)
_SENSITIVE_LINK_RE = re.compile(
    r"(?i)https?://[^\s<>\"']*(?:reset|password|passwd|token=|verify|verification|confirm|magic|"
    r"login|signin|auth|unsubscribe)[^\s<>\"']*"
)


def scrub_email_secrets(text: str) -> str:
    text = _OTP_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED-CODE]", text)
    text = _OTP_BELOW_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED-CODE]", text)
    return _SENSITIVE_LINK_RE.sub("[REDACTED-LINK]", text)


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:  # noqa: BLE001
        return value


#: how long one IMAP or SMTP exchange may take before the connector gives up
IMAP_TIMEOUT_S = 30.0
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def imap_quote(value: str) -> str:
    """``value`` as an IMAP quoted string. imaplib sends mailbox names as it gets them, so a
    folder from the model with a CR/LF or a quote would otherwise write its own command."""
    if _CONTROL_RE.search(value):
        raise RuntimeError("the folder name must not contain control characters")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def imap_search_args(
    unread_only: bool, text: str | None
) -> tuple[str | None, list[str], bytes | None]:
    """``(charset, criteria, literal)`` for ``IMAP4.search``: an ASCII term travels as a
    quoted string; anything else as a UTF-8 literal with ``CHARSET UTF-8`` (imaplib encodes
    the command line as ASCII, so a Chinese word in a quoted string used to crash)."""
    criteria: list[str] = ["UNSEEN"] if unread_only else []
    term = _CONTROL_RE.sub(" ", text or "").strip()
    if not term:
        return None, criteria or ["ALL"], None
    criteria.append("TEXT")
    try:
        term.encode("ascii")
    except UnicodeEncodeError:
        return "UTF-8", criteria, term.encode("utf-8")
    criteria.append(imap_quote(term))
    return None, criteria, None


def _body_of(msg: email.message.Message) -> str:
    from nanomuse.tools.web import html_to_markdown

    plain, html = None, None
    for part in msg.walk():
        ctype = part.get_content_type()
        if part.get_content_disposition() == "attachment":
            continue
        payload = part.get_payload(decode=True)
        if not isinstance(payload, bytes):
            continue
        charset = part.get_content_charset() or "utf-8"
        try:
            text = payload.decode(charset, errors="replace")
        except LookupError:
            text = payload.decode("utf-8", errors="replace")
        if ctype == "text/plain" and plain is None:
            plain = text
        elif ctype == "text/html" and html is None:
            html = text
    if plain:
        return plain.strip()
    if html:
        return html_to_markdown(html)
    return "(no text body)"


class _EmailBase(BaseTool):
    source: str = "mail"
    settings: EmailSettings
    vault: CredentialVault | None = None

    def _name(self, box: MailboxSettings) -> str:
        if box.name:
            return box.name
        return self.vault.resolve(box.address, strict=False) if self.vault else box.address

    def _box(self, wanted: str) -> MailboxSettings:
        """The mailbox called ``wanted`` (its name or its address); empty means the first."""
        boxes = self.settings.mailboxes()
        want = str(wanted or "").strip().lower()
        for box in boxes:
            address = self.vault.resolve(box.address, strict=False) if self.vault else box.address
            if not want or want in (box.name.lower(), address.lower()):
                return box
        names = ", ".join(self._name(b) for b in boxes)
        raise RuntimeError(f"there is no mailbox “{wanted}”; there are: {names}")

    def _creds(self, box: MailboxSettings) -> tuple[str, str]:
        address, password = box.address, box.password
        if self.vault is not None:
            address = self.vault.resolve(address)
            password = self.vault.resolve(password)
        if "{{" in address or "{{" in password or not address or not password:
            raise RuntimeError(
                "email credentials are not configured. Run `nanomuse vault set EMAIL_ADDRESS` and "
                "`nanomuse vault set EMAIL_PASSWORD`, and set connectors.email.* in config.toml"
            )
        return address, password


class ReadEmails(_EmailBase):
    name: str = "read_emails"
    description: str = (
        "Read the user's mailbox over IMAP. Returns the most recent messages (sender, date, subject, "
        "text body). Filters: unread_only, search (IMAP TEXT search), folder (default INBOX), "
        "account (a mailbox by name or address; without it every connected mailbox is read)."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "account": {"type": "string"},
            "folder": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 30},
            "unread_only": {"type": "boolean"},
            "search": {"type": "string", "description": "Free-text filter applied server-side."},
        },
    }
    risk: RiskLevel = RiskLevel.MODERATE
    reads_private_data: bool = True

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        return CallAssessment(
            risk=RiskLevel.MODERATE,
            kind=Kind.READ,
            reads_private_data=True,
            summary=f"read_emails folder={args.get('folder', 'INBOX')} limit={args.get('limit', 10)}"
            + (f" account={args['account']}" if args.get("account") else "")
            + (" unread" if args.get("unread_only") else "")
            + (f" search='{args['search']}'" if args.get("search") else ""),
        )

    async def execute(
        self,
        folder: str = "INBOX",
        limit: int = 10,
        unread_only: bool = False,
        search: str | None = None,
        account: str = "",
        **_: Any,
    ) -> ToolResult:
        boxes = self.settings.mailboxes()
        if not boxes:
            return ToolResult.fail(
                "email connector is disabled (set connectors.email.enabled=true and imap_host)"
            )
        limit = int_arg(limit, 10, 1, 30)
        try:
            if account:
                boxes = [self._box(account)]
            creds = [self._creds(b) for b in boxes]
            mailbox = imap_quote(str(folder or "INBOX"))
            charset, criteria, literal = imap_search_args(bool(unread_only), search)
        except RuntimeError as exc:
            return ToolResult.fail(str(exc))

        # several mailboxes share the number of mails, each getting at least three
        limit = limit if len(boxes) == 1 else max(3, -(-limit // len(boxes)))

        def _fetch(box: MailboxSettings, address: str, password: str) -> list[str]:
            with imaplib.IMAP4_SSL(box.imap_host, box.imap_port, timeout=IMAP_TIMEOUT_S) as imap:
                imap.login(address, password)
                status, _ = imap.select(mailbox, readonly=True)
                if status != "OK":
                    raise RuntimeError(f"cannot open folder {folder}")
                if literal is not None:
                    imap.literal = literal  # type: ignore[assignment]  # typeshed says str
                status, data = imap.search(charset, *criteria)
                ids = data[0].split() if status == "OK" and data and data[0] else []
                ids = ids[-limit:][::-1]
                out: list[str] = []
                for mid in ids:
                    status, parts = imap.fetch(mid, "(RFC822)")
                    if status != "OK" or not parts or not isinstance(parts[0], tuple):
                        continue
                    msg = email.message_from_bytes(parts[0][1])
                    body = _body_of(msg)
                    if box.scrub_secrets:
                        body = scrub_email_secrets(body)
                    if len(body) > 3000:
                        body = body[:3000] + "... [truncated]"
                    out.append(
                        f"--- #{mid.decode()} ---\n"
                        f"From: {_decode(msg.get('From'))}\nTo: {_decode(msg.get('To'))}\n"
                        f"Date: {msg.get('Date', '')}\nSubject: {_decode(msg.get('Subject'))}\n\n{body}"
                    )
                return out

        answers = await asyncio.gather(
            *(asyncio.to_thread(_fetch, b, *c) for b, c in zip(boxes, creds, strict=True)),
            return_exceptions=True,
        )
        out: list[str] = []
        failed: list[str] = []
        for box, answer in zip(boxes, answers, strict=True):
            head = f"=== Mailbox {self._name(box)} ===\n" if len(boxes) > 1 else ""
            if isinstance(answer, (imaplib.IMAP4.error, OSError, RuntimeError)):
                failed.append(f"{head}IMAP error: {answer}")
            elif isinstance(answer, BaseException):
                raise answer
            elif answer:
                out.append(head + "\n\n".join(answer))
        if failed and len(failed) == len(boxes):
            return ToolResult.fail("\n".join(failed))
        return ToolResult(output="\n\n".join([*out, *failed]) or "No messages matched.")


def _addresses(field: Any) -> list[str]:
    return [a.strip() for a in str(field or "").replace(";", ",").split(",") if a.strip()]


class SendEmail(_EmailBase):
    def delivering(self, args: dict[str, Any]) -> bool:
        return True

    name: str = "send_email"
    description: str = (
        "Send an email from the user's account over SMTP. Always show the user the draft (to, subject, "
        "body) before sending unless they explicitly asked you to send without review."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "to": {"type": "string", "description": "Comma-separated recipients."},
            "subject": {"type": "string"},
            "body": {"type": "string", "description": "Plain-text body."},
            "cc": {"type": "string"},
            "account": {
                "type": "string",
                "description": "The mailbox to send from, by name or address (default: the first).",
            },
        },
        "required": ["to", "subject", "body"],
    }
    risk: RiskLevel = RiskLevel.SENSITIVE
    egress: bool = True
    # the address book, when there is one: the card names the recipient, and a recipient
    # nobody knows is a warning (which asks even in auto mode)
    book: ContactBook | None = None

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        # A standing permission is bound to the recipient(s), never to "any email".
        to, cc = _addresses(args.get("to")), _addresses(args.get("cc"))
        plain = bool(to) and all(address(a) == a for a in (*to, *cc))
        recipients = sorted({addr.lower() for addr in (*to, *cc)})
        warnings: list[str] = []
        if self.book is not None and self.book.configured and recipients:
            known = {addr: self.book.by_email(addr) for addr in recipients}
            names = {a: f"{c.name} <{a}>" if c else a for a, c in known.items()}
            to, cc = [names[a.lower()] for a in to], [names[a.lower()] for a in cc]
            unknown = [a for a, c in known.items() if c is None]
            if unknown:
                warnings.append(
                    "not in the address book: " + ", ".join(unknown)
                    if len(unknown) > 1
                    else f"{unknown[0]} is not in the address book"
                )
        sender = ""
        said_from = ""
        host = self.settings.smtp_host
        try:
            box = self._box(str(args.get("account") or ""))
            host = box.smtp_host
            if len(self.settings.mailboxes()) > 1:
                said_from = self._name(box)
                sender = f" from={said_from}"
        except RuntimeError:
            pass  # execute says which mailboxes there are
        return CallAssessment(
            risk=RiskLevel.SENSITIVE,
            kind=Kind.SEND,
            egress=True,
            egress_target=host or None,
            target=",".join(recipients) or None,
            summary=(
                f"send_email{sender} to={', '.join(to)}"
                + (f" cc={', '.join(cc)}" if cc else "")
                + f" subject={str(args.get('subject', ''))[:80]!r}"
            ),
            whole=Whole(
                what="mail",
                # a name the model wrote before an address is no name to go by
                to=to if plain else [],
                cc=cc if plain else [],
                sender=said_from,
                subject=str(args.get("subject") or ""),
                text=str(args.get("body") or ""),
                rest={
                    k: str(v)
                    for k, v in args.items()
                    if v and k not in ("subject", "body", *(("to", "cc") if plain else ()))
                },
                unshown=not plain,
            )
            if recipients
            else None,
            warnings=warnings,
        )

    async def execute(
        self,
        to: str = "",
        subject: str = "",
        body: str = "",
        cc: str | None = None,
        account: str = "",
        **_: Any,
    ) -> ToolResult:
        if not self.settings.mailboxes():
            return ToolResult.fail(
                "email connector is disabled (set connectors.email.enabled=true and smtp_host)"
            )
        if not to.strip():
            return ToolResult.fail("`to` is required")
        try:
            box = self._box(account)
            address, password = self._creds(box)
        except RuntimeError as exc:
            return ToolResult.fail(str(exc))
        if not box.smtp_host:
            return ToolResult.fail("this mailbox has no server for sending (smtp_host)")

        def _send() -> None:
            msg = EmailMessage()
            msg["From"] = address
            msg["To"] = to
            if cc:
                msg["Cc"] = cc
            msg["Subject"] = subject
            msg["Date"] = email.utils.formatdate(localtime=True)
            msg.set_content(body)
            if box.smtp_starttls:
                with smtplib.SMTP(box.smtp_host, box.smtp_port, timeout=30) as smtp:
                    smtp.ehlo()
                    smtp.starttls()
                    smtp.login(address, password)
                    smtp.send_message(msg)
            else:
                with smtplib.SMTP_SSL(box.smtp_host, box.smtp_port, timeout=30) as smtp:
                    smtp.login(address, password)
                    smtp.send_message(msg)

        try:
            await asyncio.to_thread(_send)
        except ValueError as exc:  # a header with a line break in it: the stdlib refuses
            return ToolResult.fail(f"cannot build the message: {exc}")
        except (smtplib.SMTPException, OSError) as exc:
            return ToolResult.fail(f"SMTP error: {exc}")
        return ToolResult(
            output=f"Email sent to {to}" + (f" (cc {cc})" if cc else "") + f": {subject}"
        )


__all__ = ["ReadEmails", "SendEmail", "scrub_email_secrets"]
