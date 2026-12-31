from __future__ import annotations

import pytest

from puck_tresor.sites import (
    DOMAIN,
    EXACT,
    HOST,
    NEVER,
    REGEX,
    STARTS_WITH,
    BadAddress,
    SavedUri,
    allowed,
    parse,
)


def ok(saved: str, match: int | None, page: str) -> bool:
    return allowed([SavedUri(saved, match)], parse(page))


@pytest.mark.parametrize(
    "url",
    [
        "http://shop.example",
        "HTTP://shop.example",
        "ftp://shop.example",
        "javascript:alert(1)",
        "data:text/html,x",
        "about:blank",
        "",
        "shop.example",
        "//shop.example",
        "https://",
        "https:///login",
        "https://shop.example@evil.example/",
        "https://@evil.example/",
        "https://user:pw@shop.example/",
        "https://shop.example\\@evil.example/",
        "https://shop.example\\.evil.example/",
        "https://shop.example /",
        " https://shop.example/",
        "https://shop\n.example/",
        "https://shop\u00a0.example/",
        "https://shop.example./",
        "https://.shop.example/",
        "https://shop..example/",
        "https://*.shop.example/",
        "https://shop_a.example/",
        "https://-shop.example/",
        "https://shop.example:0/",
        "https://shop.example:99999/",
        "https://shop.example:x/",
        "https://shop%2eexample/",
        "https://[::1%25eth0]/",
        "https://[::1/",
        # other spellings of an IP address
        "https://2130706433/",
        "https://127.1/",
        "https://0x7f000001/",
        "https://0177.0.0.1/",
        "https://\uff11\uff12\uff17.0.0.1/",
        "https://shop.example/a/../b",
        "https://shop.example/a/%2e%2E/b",
        "https://xn--zzzzzzzz-.example/",
        "https://" + "a" * 64 + ".example/",
        "https://shop.example/" + "a" * 5000,
    ],
)
def test_refused_addresses(url: str) -> None:
    with pytest.raises(BadAddress):
        parse(url)
    with pytest.raises(BadAddress):
        parse(None)  # type: ignore[arg-type]


@pytest.mark.parametrize("match", [None, DOMAIN])
def test_base_domain(match: int | None) -> None:
    assert ok("https://shop.com", match, "https://shop.com/login?a=b#c")
    assert ok("https://www.shop.com/x", match, "https://login.shop.com/")
    assert ok("shop.com", match, "https://SHOP.com:443/")
    assert ok("http://shop.com", match, "https://shop.com/")
    assert ok("http://shop.com:80/a", match, "https://shop.com/")
    assert ok("https://a.shop.co.uk", match, "https://b.shop.co.uk/")
    for page in (
        "https://shop.com.evil.com/",
        "https://evilshop.com/",
        "https://shop.de/",
        "https://evil.com/shop.com",
        "https://evil.com/?https://shop.com",
        "https://evil.com/#shop.com",
        "https://shop.com:8443/",
    ):
        assert not ok("https://shop.com", match, page)


def test_public_suffixes_are_not_one_site() -> None:
    assert not ok("https://shop.co.uk", None, "https://evil.co.uk/")
    assert not ok("https://co.uk", None, "https://evil.co.uk/")
    assert not ok("https://com", None, "https://evil.com/")
    # hosting on a shared domain (the list's private part)
    assert not ok("https://me.github.io", None, "https://evil.github.io/")
    assert not ok("https://github.io", None, "https://evil.github.io/")
    assert ok("https://me.github.io", None, "https://www.me.github.io/")


def test_local_names_and_addresses_match_whole_only() -> None:
    assert ok("https://nas.lan", None, "https://nas.lan/")
    assert not ok("https://nas.lan", None, "https://evil.lan/")
    assert not ok("https://nas.lan", None, "https://evil.nas.lan/")
    assert ok("https://nas", None, "https://nas/")
    assert ok("https://192.0.2.1:8443", None, "https://192.0.2.1:8443/")
    assert not ok("https://192.0.2.1", None, "https://192.0.2.1:8443/")
    assert not ok("https://192.0.2.1", None, "https://192.0.2.2/")
    assert not ok("https://192.0.2.1", None, "https://192.0.2.1.evil.com/")
    assert ok("https://[2001:db8::1]", None, "https://[2001:DB8:0::1]/")
    assert not ok("https://[2001:db8::1]", None, "https://[2001:db8::2]/")


def test_punycode() -> None:
    assert ok("https://bücher.de", None, "https://xn--bcher-kva.de/")
    assert ok("https://xn--bcher-kva.de", None, "https://www.BÜCHER.de/")
    assert not ok("https://bucher.de", None, "https://bücher.de/")
    # a Cyrillic a, and ß, which is a letter of its own in browsers
    assert not ok("https://apple.com", None, "https://\u0430pple.com/")
    assert not ok("https://strasse.de", None, "https://straße.de/")
    # written wide, the same host in every browser
    assert ok("https://shop.com", None, "https://\uff53hop\u3002com/")


def test_host() -> None:
    assert ok("https://login.shop.com/a", HOST, "https://login.shop.com/b")
    assert ok("https://login.shop.com:8443", HOST, "https://login.shop.com:8443/b")
    assert not ok("https://login.shop.com", HOST, "https://login.shop.com:8443/")
    assert not ok("https://login.shop.com", HOST, "https://shop.com/")
    assert not ok("https://shop.com", HOST, "https://login.shop.com/")


def test_starts_with_stays_on_its_host() -> None:
    assert ok("https://shop.com/account", STARTS_WITH, "https://shop.com/account/login")
    assert not ok("https://shop.com/account", STARTS_WITH, "https://shop.com/other")
    assert not ok("https://shop.com", STARTS_WITH, "https://shop.com.evil.com/")
    assert not ok("https://shop.com", STARTS_WITH, "https://shop.community/")
    assert not ok("https://", STARTS_WITH, "https://evil.com/")
    assert not ok("https", STARTS_WITH, "https://evil.com/")


def test_exact() -> None:
    assert ok("https://shop.com/login", EXACT, "https://shop.com/login")
    assert not ok("https://shop.com/login", EXACT, "https://shop.com/login?x=1")
    assert not ok("https://shop.com/login", EXACT, "https://shop.com/login/")
    assert not ok("http://shop.com/login", EXACT, "https://shop.com/login")


def test_regular_expressions_and_unknown_kinds_never_match() -> None:
    assert not ok("^https://shop\\.com/", REGEX, "https://shop.com/")
    assert not ok(".*", REGEX, "https://evil.com/")
    assert not ok("https://shop.com", REGEX, "https://shop.com/")
    assert not ok("https://shop.com", 6, "https://shop.com/")


def test_never_wins_over_every_other_address() -> None:
    entry = [SavedUri("https://shop.com"), SavedUri("https://forum.shop.com", NEVER)]
    assert allowed(entry, parse("https://shop.com/"))
    assert allowed(entry, parse("https://login.shop.com/"))
    assert not allowed(entry, parse("https://forum.shop.com/"))
    assert not allowed(entry, parse("https://forum.shop.com:8443/"))
    assert not allowed(entry, parse("https://old.forum.shop.com/"))
    assert not ok("https://shop.com", NEVER, "https://shop.com/")
    both = [SavedUri("https://shop.com", EXACT), SavedUri("shop.com", NEVER)]
    assert not allowed(both, parse("https://shop.com"))
    # a forbidden address nobody can read forbids everything
    unread = [SavedUri("https://shop.com"), SavedUri("https://*.shop.com", NEVER)]
    assert not allowed(unread, parse("https://shop.com/"))


@pytest.mark.parametrize("saved", ["", "androidapp://com.shop", "https://", "https://a b", "*"])
def test_unreadable_saved_addresses_match_nothing(saved: str) -> None:
    for match in (None, *range(7)):
        assert not ok(saved, match, "https://shop.com/")
    assert not allowed([], parse("https://shop.com/"))
