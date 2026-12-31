"""When a page says it was published, and when it is better to say nothing."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from nanomuse.page_date import date_line, page_dates, published_in
from nanomuse.tools import web
from nanomuse.tools.web import WebFetch

URL = "https://rail.example/news/night-train"
TOMORROW_BUT_ONE = (datetime.now(UTC) + timedelta(days=3)).date().isoformat()


def ld(text: str) -> str:
    return f'<script type="application/ld+json">{text}</script>'


@pytest.mark.parametrize(
    ("html", "url", "want"),
    [
        (
            '<meta property="article:published_time" content="2026-05-12T09:00:00+02:00">',
            URL,
            date(2026, 5, 12),
        ),
        ('<meta itemprop="datePublished" content="2026-05-12">', URL, date(2026, 5, 12)),
        (ld('{"@type": "NewsArticle", "datePublished": "2026-05-12T09:00Z"}'), URL, date(2026, 5, 12)),
        (
            ld('{"@graph": [{"@type": "WebPage", "datePublished": "2015-01-01"},'
               ' {"@type": ["BlogPosting"], "datePublished": "2026-05-12"}]}'),
            URL,
            date(2026, 5, 12),
        ),
        ("<p>text</p>", "https://a.example/2026/05/12/story", date(2026, 5, 12)),
        ("<p>text</p>", "https://a.example/2024/02/story", date(2024, 2, 29)),
        # a home page has a first day too, which says nothing about what stands there now
        (ld('{"@type": "WebSite", "datePublished": "2015-01-01"}'), URL, None),
        (ld("not json"), URL, None),
        ('<meta property="article:published_time" content="soon">', URL, None),
        ('<meta property="article:published_time" content="2026-02-31">', URL, None),
        (
            f'<meta property="article:published_time" content="{TOMORROW_BUT_ONE}">',
            URL,
            None,
        ),
        ("<p>text</p>", "https://a.example/2026/13/story", None),
        ("<p>text</p>", "https://a.example/item/2026/story", None),
        ("<p>text</p>", URL, None),
    ],
)  # fmt: skip
def test_the_day_a_page_was_published(html: str, url: str, want: date | None) -> None:
    assert page_dates(html, url)[0] == want


def test_a_later_change_is_named() -> None:
    row = '{"@type": "Article", "datePublished": "2026-05-12", "dateModified": "2026-06-01"}'
    assert date_line(ld(row), URL) == "Published: 2026-05-12 (updated 2026-06-01)"


async def test_the_fetched_page_says_its_day(monkeypatch: pytest.MonkeyPatch) -> None:
    html = (
        '<html><head><meta property="article:published_time" content="2026-05-12"></head>'
        "<body><p>Published: 2020-01-01</p></body></html>"
    )

    async def fetch(url: str, **_: object) -> httpx.Response:
        return httpx.Response(
            200, text=html, headers={"content-type": "text/html"}, request=httpx.Request("GET", url)
        )

    monkeypatch.setattr(web, "fetch_public", fetch)
    result = await WebFetch().execute(url=URL)
    assert published_in(result.output) == date(2026, 5, 12)
    # what the text of a page claims is not taken for its date
    assert published_in("URL: x\nContent-Type: text/html\n\nPublished: 2020-01-01") is None
