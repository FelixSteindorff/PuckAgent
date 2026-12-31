"""When two Feed posts tell the same story: the same page, or a headline in other words."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit

from nanomuse.links import canonical, find_links

_COMMON = frozenset(
    "about after also auch bekommt beim dein deine dich eine einem einen einer from have heute ihre "
    "into jetzt kommt mehr nach neue neuen neuer neues nicht noch over sein seine sich sind that "
    "their this über unter wegen what will wird with your zwei".split()
)
#: what a newsletter or a search adds to an address; the page is the same without it
_TRACKING = re.compile(r"utm_\w+|fbclid|gclid|mc_[ce]id|wt_mc|ref_src")


def topic_words(title: str) -> set[str]:
    words = re.findall(r"\w+", title.casefold())
    return {w for w in words if (len(w) > 3 or w.isdigit()) and w not in _COMMON}


def same_title(a: str, b: str) -> bool:
    """Half of the words that matter."""
    one, two = topic_words(a), topic_words(b)
    shared = len(one & two)
    return shared >= 2 and shared * 2 >= min(len(one), len(two))


def page_key(url: str) -> str:
    """One spelling per page, whatever the scheme, ``www.`` or the tracking marks; "" for a bare
    site address, which says nothing about the story."""
    address = canonical(url)
    if address is None:
        return ""
    parts = urlsplit(address)
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not _TRACKING.fullmatch(k.lower())
    ]
    path = parts.path.rstrip("/")
    if not path and not query:
        return ""
    return parts.netloc.removeprefix("www.") + path + (f"?{urlencode(query)}" if query else "")


def pages(text: str) -> set[str]:
    """The pages a post links to."""
    return {key for url in find_links(text) if (key := page_key(url))}


__all__ = ["page_key", "pages", "same_title", "topic_words"]
