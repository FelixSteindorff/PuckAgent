"""An answer as sentences to be read aloud: the words without the marks, and no secrets.

What makes no sense by ear is left out: code, tables, addresses of pages. A sentence that may
hold a password or a code is replaced: whoever is in the room would hear it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from nanomuse.mail_step import secret

#: a service takes 4096 characters at most (docs/voice.md); a sentence stays far below
MOST = 400
#: shorter ones go together with the next, so that the voice does not stop after every word
LEAST = 40

_FENCE = re.compile(r"(?ms)^[ \t]*(```|~~~).*?(?:^[ \t]*\1[ \t]*$|\Z)")
_TABLE = re.compile(r"(?m)^[ \t]*\|.*\|[ \t]*$\n?")
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_URL = re.compile(r"<?\bhttps?://(?:www\.)?([^\s/<>)\]]+)[^\s<>)\]]*>?")
_LEAD = re.compile(r"(?m)^[ \t]*(?:#{1,6}[ \t]+|>[ \t]?|[-*+•][ \t]+(?:\[[ xX]\][ \t]+)?)")
_RULE = re.compile(r"(?m)^[ \t]*(?:[-*_][ \t]*){3,}$")
_MARKS = re.compile(r"(\*\*|__|~~|`|(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w))")
_TAG = re.compile(r"</?[a-zA-Z][^>\n]*>")
_VAULT = re.compile(r"\{\{vault:[^}]*\}\}")
_ENDS = re.compile(r"[.!?…][\"'”“»)]*(?=\s)|[。！？](?=.)|\n+")
#: a full stop after these does not end a sentence
_SHORT = re.compile(
    r"(?:^|[\s(])(?:\w|\d{1,2}|bzw|ca|dr|etc|evtl|ggf|inkl|mr|mrs|ms|nr|prof|st|\w*str|tel|usw|vgl"
    r"|e\.g|i\.e|z\.\s?b|d\.\s?h|u\.\s?a)\.$",
    re.IGNORECASE,
)
#: "the password for the guests is as follows:", with the password after it
_ANNOUNCED = re.compile(
    r"(?i)\b\w*(?:passwort|kennwort|password|passphrase|code|pin)\b[^.!?\n]{0,60}?(?:[:=]|\blautet\b)"
)
#: and with what it is in the next sentence
_ANNOUNCES = re.compile(r"(?i)(?:[:=]|\b(?:is|are|ist|sind|lautet|lauten))\W*$")
_WITHHELD = {
    "de": "Hier steht etwas, das wie ein Passwort oder ein Code aussieht. Es steht im Chat.",
    "zh": "这里有像密码或验证码的内容，请在聊天里查看。",
    "ja": "ここにはパスワードやコードのようなものがあります。チャットで確認してください。",
}
_WITHHELD_EN = "There is something here that looks like a password or a code. It is in the chat."


def plain(text: str) -> str:
    """The words of a Markdown text."""
    for pattern, by in (
        (_FENCE, "\n"),
        (_TABLE, ""),
        (_RULE, ""),
        (_IMAGE, r"\1"),
        (_LINK, r"\1"),
        (_URL, r"\1"),
        (_LEAD, ""),
        (_VAULT, ""),
        (_TAG, ""),
        (_MARKS, ""),
    ):
        text = pattern.sub(by, text)
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", text)).strip()


def _cut(sentence: str) -> list[str]:
    """One that is too long, at a comma or a space."""
    out = []
    while len(sentence) > MOST:
        at = max(sentence.rfind(mark, LEAST, MOST) for mark in (", ", "; ", "，", "、"))
        at = at + 1 if at > 0 else sentence.rfind(" ", LEAST, MOST)
        at = at if at > 0 else MOST
        out.append(sentence[:at].strip())
        sentence = sentence[at:].strip()
    return [*out, sentence] if sentence else out


def _split(words: str) -> list[str]:
    found, start = [], 0
    for end in _ENDS.finditer(words):
        piece = words[start : end.end()]
        if words[end.start()] == "." and _SHORT.search(piece.rstrip("\"'”“»)")):
            continue
        found.append(piece.strip())
        start = end.end()
    return [*found, words[start:].strip()]


def sentences(text: str, language: str = "") -> list[str]:
    """``text`` in the pieces it is spoken in. The first one is as short as it is written, so
    that the voice begins early."""
    # a line of a list or a heading ends without a mark, and the voice would read on
    words = re.sub(r"(?<=\w)(?=[ \t]*\n)", ".", plain(text))
    out: list[str] = []
    for piece in (part for one in _split(words) for part in _cut(one)):
        if not re.search(r"\w", piece):
            continue
        if len(out) > 1 and len(out[-1]) < LEAST and len(out[-1]) + len(piece) < MOST:
            out[-1] = f"{out[-1]} {piece}"
        else:
            out.append(piece)
    instead = _WITHHELD.get(language.split("-")[0].lower(), _WITHHELD_EN)
    # a code can stand in the sentence after the one that announces it
    risky = {at for at, piece in enumerate(out) if secret(piece) or _ANNOUNCED.search(piece)}
    risky |= {at + 1 for at in risky if at + 1 < len(out) and _ANNOUNCES.search(out[at])}
    for at in range(1, len(out)):
        if not {at - 1, at} & risky and secret(f"{out[at - 1]} {out[at]}"):
            risky |= {at - 1, at}
    safe = [instead if at in risky else piece for at, piece in enumerate(out)]
    return [p for at, p in enumerate(safe) if not (p == instead and at and safe[at - 1] == p)]


@dataclass
class Piece:
    """What is spoken in one go. ``words`` are the answer's own, ``said`` is what the voice gets:
    another sentence where a password or a code may stand."""

    said: str
    words: str


#: with a word for a code after it, a number becomes one: such a piece waits for the next
_COULD_BE = " Code"
_OPENS_FENCE = re.compile(r"[ \t]*(`{3,}|~{3,})")
_MAY_FENCE = re.compile(r"[ \t]*(?:`{0,2}|~{0,2})\Z")


class Cutter:
    """:func:`sentences` for a text that is still being written: what is ready is given out at
    once, and it comes to the same pieces in the end. Code, tables and addresses are left out
    here too, so a block that has begun is waited for until it is over."""

    def __init__(self, language: str = ""):
        self._instead = _WITHHELD.get(language.split("-")[0].lower(), _WITHHELD_EN)
        self._text = ""
        self._line_begins = True
        self._given = 0
        self._short = ""  # a piece too short to stand alone
        self._held: str | None = None  # the last piece, when the next can make a secret of it
        self._before = ""
        self._before_risky = False
        self._withheld = False

    def feed(self, more: str) -> list[Piece]:
        self._text += more
        return self._take(over=False)

    def end(self) -> list[Piece]:
        out = self._take(over=True)
        if self._short:
            short, self._short = self._short, ""
            out += self._judge(short)
        if self._held is not None:
            held, self._held = self._held, None
            out += self._give(held, False)
        return out

    # ------------------------------------------------------------------ cutting
    def _take(self, over: bool) -> list[Piece]:
        out: list[Piece] = []
        while self._text:
            part = self._next(over)
            if part is None:
                break
            for one in _split(plain(part)):
                for piece in _cut(one):
                    out += self._collect(piece)
        return out

    def _next(self, over: bool) -> str | None:
        """The next part of the text that is complete; None while it has to be waited for."""
        text = self._text
        if self._line_begins:
            fence = _OPENS_FENCE.match(text)
            if fence:
                closed = re.compile(rf"\n[ \t]*{re.escape(fence[1][:3])}[ \t]*(\n|\Z)").search(
                    text, fence.end()
                )
                if closed and (closed[1] or over):
                    return self._cut_off(closed.end(), skip=True)
                return self._cut_off(len(text), skip=True) if over else None
            if not over and _MAY_FENCE.match(text):
                return None
            if text.lstrip(" \t").startswith("|"):
                stop = text.find("\n")
                if stop < 0 and not over:
                    return None
                row = text if stop < 0 else text[: stop + 1]
                if _TABLE.fullmatch(row):
                    return self._cut_off(len(row), skip=True)
        line = text.find("\n")
        for end in _ENDS.finditer(text):
            if text[end.start()] == "\n":
                break
            if line >= 0 and end.start() > line:
                break
            piece = text[: end.end()]
            if text[end.start()] == "." and _SHORT.search(piece.rstrip("\"'”“»)*_")):
                continue
            if _within_marks(piece):
                continue
            return self._cut_off(end.end())
        if line >= 0:
            # a line of a list or a heading ends without a mark, and the voice would read on
            part = self._cut_off(line + 1).rstrip()
            return f"{part}." if re.search(r"\w[*_`~]*$", part) else part
        return self._cut_off(len(text)) if over else None

    def _cut_off(self, at: int, skip: bool = False) -> str:
        part, self._text = self._text[:at], self._text[at:]
        self._line_begins = part.endswith("\n")
        if not self._line_begins and not skip:
            self._text = self._text.lstrip(" \t")
        return "" if skip else part

    def _collect(self, piece: str) -> list[Piece]:
        if not re.search(r"\w", piece):
            return []
        if self._short:
            if len(self._short) + len(piece) < MOST:
                piece = f"{self._short} {piece}"
                self._short = ""
            else:
                short, self._short = self._short, ""
                return self._judge(short) + self._collect(piece)
        if self._given and len(piece) < LEAST:
            self._short = piece
            return []
        self._given += 1
        return self._judge(piece)

    # ------------------------------------------------------------------ what is not said
    def _judge(self, piece: str) -> list[Piece]:
        """A code can stand in the sentence after the one that announces it, or before."""
        out: list[Piece] = []
        before, was_risky = self._before, self._before_risky
        risky = bool(
            secret(piece)
            or _ANNOUNCED.search(piece)
            or (was_risky and before and _ANNOUNCES.search(before))
        )
        both = bool(before) and not risky and not was_risky and secret(f"{before} {piece}")
        if self._held is not None:
            held, self._held = self._held, None
            out += self._give(held, both)
        risky = risky or both
        self._before, self._before_risky = piece, risky
        if not risky and secret(piece + _COULD_BE):
            self._held = piece
            return out
        return out + self._give(piece, risky)

    def _give(self, piece: str, risky: bool) -> list[Piece]:
        again, self._withheld = self._withheld and risky, risky
        if again:
            return []
        return [Piece(self._instead if risky else piece, piece)]


def _within_marks(piece: str) -> bool:
    """Whether ``piece`` ends in the middle of a link or of code within a line."""
    if piece.count("`") % 2:
        return True
    opened = piece.rfind("[")
    if opened < 0:
        return False
    closed = piece.find("]", opened)
    if closed < 0:
        return True
    return piece[closed + 1 : closed + 2] == "(" and ")" not in piece[closed:]


def says_all(text: str) -> bool:
    """Whether hearing :func:`sentences` of ``text`` is hearing all of it: nothing in it is left
    out or replaced. The way behind the name of a website does not count."""
    if any(p.search(text) for p in (_FENCE, _TABLE, _IMAGE, _VAULT)):
        return False
    return not any(p in (*_WITHHELD.values(), _WITHHELD_EN) for p in sentences(text))


__all__ = ["Cutter", "Piece", "plain", "says_all", "sentences"]
