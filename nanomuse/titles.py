"""What a document calls itself: the title of a page, the first heading of a Markdown text.

A card in the chat and the open document are named after it. The title is somebody else's text:
it is shortened, stays one line, and every client shows it as text.
"""

from __future__ import annotations

import html
import re
import unicodedata
from pathlib import Path

from nanomuse.workspace import open_inside

#: how much of a file is read for it
HEAD = 64 * 1024
LONGEST = 100

PAGES = (".html", ".htm")
MARKDOWN = (".md", ".markdown")


def document_title(root: Path, path: Path) -> str:
    """The title of the file, or "" where it has none or cannot be read. Whether ``path`` may
    be read at all is for the caller to check."""
    kind = path.suffix.lower()
    if kind not in PAGES + MARKDOWN or not path.is_file():
        return ""
    try:
        with open_inside(root, path) as file:
            text = bytes(file.read(HEAD)).decode("utf-8-sig", errors="replace")
    except (OSError, ValueError):
        return ""
    return one_line(_of_page(text) if kind in PAGES else _of_markdown(text))


def one_line(text: str) -> str:
    """Without line breaks, control characters and marks that turn the reading direction."""
    text = "".join(" " if unicodedata.category(c) == "Cc" else c for c in text[: LONGEST * 10])
    text = " ".join(re.sub("[\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", text).split())
    return text if len(text) <= LONGEST else text[: LONGEST - 1].rstrip() + "…"


def _of_page(text: str) -> str:
    text = _without_comments(text)
    low = text.lower()
    # a <title> in a drawing is the drawing's
    ends = [at for at in (low.find("<body"), low.find("<svg")) if at >= 0]
    found = re.search(r"<title(?=[\s>])", low[: min(ends, default=len(low))])
    if found is None:
        return ""
    start = low.find(">", found.end()) + 1
    end = low.find("</title", start)
    return html.unescape(text[start:end]) if 0 < start <= end else ""


def _without_comments(text: str) -> str:
    parts = []
    at = 0
    while (start := text.find("<!--", at)) >= 0:
        parts.append(text[at:start])
        end = text.find("-->", start + 4)
        if end < 0:
            return "".join(parts)
        at = end + 3
    return "".join((*parts, text[at:]))


def _of_markdown(text: str) -> str:
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":  # front matter
        end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), 0)
        lines = lines[end + 1 :] if end else lines
    fence = before = ""
    for line in lines:
        bare = line.strip()
        if fence:
            fence = "" if bare.startswith(fence) else fence
            continue
        if bare.startswith(("```", "~~~")):
            fence, before = bare[:3], ""
            continue
        marks = len(bare) - len(bare.lstrip("#"))
        if not line.startswith("    ") and 1 <= marks <= 6 and bare[marks : marks + 1].isspace():
            return _plain(bare[marks:].strip().rstrip("#"))
        if before and bare and not bare.strip("="):  # a heading underlined with ===
            return _plain(before)
        before = bare
    return ""


def _plain(text: str) -> str:
    """A heading without its Markdown."""
    text = text[: LONGEST * 10]
    text = re.sub(r"!?\[([^\[\]]*)\]\([^()]*\)", r"\1", text)
    text = re.sub(r"</?[a-zA-Z][^<>]*>", "", text)
    text = re.sub(r"[*`]|~~|(?<!\w)_+|_+(?!\w)", "", text)
    return html.unescape(text)
