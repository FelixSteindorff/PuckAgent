"""Whether a saved entry may be used on a page. In doubt the answer is no.

Follows Bitwarden's match detection, stricter where a mistake would hand a password to the
wrong site: only https, the port has to agree, *Starts with* stays on its own host, *Regular
expression* never matches, and *Never* forbids its host even when another address of the
same entry would allow it.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import unquote, urlsplit

import idna
from publicsuffixlist import PublicSuffixList

DOMAIN, HOST, STARTS_WITH, EXACT, REGEX, NEVER = range(6)

_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
# a backslash, a space or a control character is read differently by different parsers
_ODD = re.compile(r"[\x00-\x20\x7f-\xa0\\]")


class BadAddress(ValueError):
    """Not an address a login is handed out for."""


@dataclass(frozen=True)
class SavedUri:
    uri: str
    match: int | None = None


@dataclass(frozen=True)
class Site:
    host: str
    port: int
    url: str


@lru_cache(maxsize=1)
def _suffixes() -> PublicSuffixList:
    # an ending the list does not know (.lan, .internal) has no registrable domain
    return PublicSuffixList(accept_unknown=False)


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _host(raw: str) -> str:
    """The host as browsers write it: lower case, Punycode, an IP address in its usual form."""
    if "%" in raw:
        raise BadAddress("host")
    try:
        return str(ipaddress.ip_address(raw))
    except ValueError:
        pass
    try:
        host = idna.encode(raw, uts46=True, std3_rules=True).decode().lower()
    except (idna.IDNAError, UnicodeError) as exc:
        raise BadAddress("host") from exc
    labels = host.split(".")
    if len(host) > 253 or not all(_LABEL.fullmatch(label) for label in labels):
        raise BadAddress("host")
    # browsers read 2130706433, 127.1 and 0x7f.1 as IP addresses
    if labels[-1].isdigit() or re.fullmatch(r"0x[0-9a-f]*", labels[-1]):
        raise BadAddress("host")
    return host


def parse(url: str) -> Site:
    """The https page a login is asked for."""
    if not isinstance(url, str) or len(url) > 4096 or _ODD.search(url):
        raise BadAddress("url")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise BadAddress("url") from exc
    if parts.scheme != "https" or not parts.hostname or "@" in parts.netloc or port == 0:
        raise BadAddress("url")
    if any(unquote(segment) in (".", "..") for segment in parts.path.split("/")):
        raise BadAddress("url")
    return Site(_host(parts.hostname), port or 443, url)


def _parse_saved(uri: str) -> Site:
    """A saved address: ``shop.example`` and an old ``http://`` bookmark count as https."""
    uri = uri.strip()
    if "://" not in uri:
        uri = "https://" + uri
    elif uri[:7].lower() == "http://":
        uri = "https://" + uri[7:]
        parts = urlsplit(uri)
        if parts.port == 80:
            uri = parts._replace(netloc=parts.netloc.rsplit(":", 1)[0]).geturl()
    return parse(uri)


def registrable_domain(host: str) -> str | None:
    """``shop.co.uk`` for ``www.shop.co.uk``; None for an IP address, a local name and a public
    suffix itself (``github.io``): those match as a whole host only."""
    if _is_ip(host):
        return None
    return _suffixes().privatesuffix(host) or None


def same_site(a: str, b: str) -> bool:
    if a == b:
        return True
    domain = registrable_domain(a)
    return domain is not None and domain == registrable_domain(b)


def _matches(saved: SavedUri, page: Site) -> bool:
    try:
        known = _parse_saved(saved.uri)
    except ValueError:
        return False
    if known.port != page.port:
        return False
    if saved.match in (None, DOMAIN):
        return same_site(known.host, page.host)
    if known.host != page.host:
        return False
    if saved.match == HOST:
        return True
    if saved.match == STARTS_WITH:
        return page.url.startswith(saved.uri)
    return saved.match == EXACT and page.url == saved.uri


def _forbids(saved: SavedUri, page: Site) -> bool:
    if saved.match != NEVER:
        return False
    try:
        host = _parse_saved(saved.uri).host
    except ValueError:
        # what is forbidden cannot be read, so nothing is allowed
        return True
    return page.host == host or (not _is_ip(host) and page.host.endswith("." + host))


def allowed(saved: Iterable[SavedUri], page: Site) -> bool:
    uris = list(saved)
    if any(_forbids(uri, page) for uri in uris):
        return False
    return any(_matches(uri, page) for uri in uris)
