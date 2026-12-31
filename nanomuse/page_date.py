"""When a web page says it was published. A page that does not say so clearly has no date here:
a wrong one would do more harm than none."""

from __future__ import annotations

import calendar
import json
import re
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

_DAY = re.compile(r"\s*(\d{4})-(\d\d)-(\d\d)(?!\d)")
_IN_ADDRESS = re.compile(r"/(20\d\d)[/-](\d\d)(?:[/-](\d\d))?(?=[/-])")
#: what counts as an article in schema.org; a home or product page keeps its first day for ever
_ARTICLE = re.compile(r"Article|Posting|Report$|^VideoObject$|^PodcastEpisode$")
_PUBLISHED = ("article:published_time", "og:published_time", "datepublished", "dc.date.issued")
_UPDATED = ("article:modified_time", "og:updated_time", "datemodified")
#: the line ``web_fetch`` puts above the text of a page
LINE = re.compile(r"^Published: (\d{4}-\d\d-\d\d)", re.MULTILINE)


def parse_day(text: Any) -> date | None:
    """The day an ISO time names; None for anything else and for a day that cannot be."""
    found = _DAY.match(str(text or ""))
    return _day(*map(int, found.groups())) if found else None


def _day(year: int, month: int, day: int) -> date | None:
    try:
        when = date(year, month, day)
    except ValueError:
        return None
    # a date to come is not one of publication; a day's grace for the time zones
    in_reach = 1990 <= year and when <= datetime.now(UTC).date() + timedelta(days=1)
    return when if in_reach else None


def page_dates(html: str, url: str) -> tuple[date | None, date | None]:
    """The days a page was published and last changed."""
    from bs4 import BeautifulSoup, SoupStrainer

    soup = BeautifulSoup(html, "html.parser", parse_only=SoupStrainer(["meta", "script"]))
    said: dict[str, str] = {}
    for tag in soup.find_all("meta"):
        name = tag.get("property") or tag.get("name") or tag.get("itemprop") or ""
        said.setdefault(str(name).lower(), str(tag.get("content") or ""))
    published = next((d for n in _PUBLISHED if (d := parse_day(said.get(n)))), None)
    updated = next((d for n in _UPDATED if (d := parse_day(said.get(n)))), None)
    if published is None:
        for tag in soup.find_all("script", type="application/ld+json"):
            try:
                rows = list(_articles(json.loads(tag.get_text())))
            except (ValueError, RecursionError):
                continue
            if row := next((r for r in rows if parse_day(r.get("datePublished"))), None):
                published = parse_day(row.get("datePublished"))
                updated = updated or parse_day(row.get("dateModified"))
                break
    return published or _from_address(url), updated


def _articles(data: Any) -> Iterator[dict[str, Any]]:
    """The articles a page describes itself as; not those it merely lists."""
    for row in data if isinstance(data, list) else [data]:
        if not isinstance(row, dict):
            continue
        kinds = row.get("@type")
        if any(_ARTICLE.search(str(k)) for k in (kinds if isinstance(kinds, list) else [kinds])):
            yield row
        if "@graph" in row:
            yield from _articles(row["@graph"])


def _from_address(url: str) -> date | None:
    """``/2026/05/a-story``; with a month only, its last day: never older than the page is."""
    found = _IN_ADDRESS.search(urlsplit(url).path)
    if not found:
        return None
    year, month = int(found[1]), int(found[2])
    if not 1 <= month <= 12:
        return None
    today = datetime.now(UTC).date()
    if found[3]:
        return _day(year, month, int(found[3]))
    return _day(year, month, 1) and min(
        date(year, month, calendar.monthrange(year, month)[1]), today
    )


def date_line(html: str, url: str) -> str:
    """What stands above the text of a page; "" without a date."""
    published, updated = page_dates(html, url)
    if published is None:
        return ""
    later = updated is not None and updated > published + timedelta(days=1)
    return f"Published: {published}" + (f" (updated {updated})" if later else "")


def published_in(output: str) -> date | None:
    """The day in the head of a ``web_fetch`` answer; the text of the page does not count."""
    found = LINE.search(output.split("\n\n", 1)[0])
    return parse_day(found[1]) if found else None


__all__ = ["date_line", "page_dates", "parse_day", "published_in"]
