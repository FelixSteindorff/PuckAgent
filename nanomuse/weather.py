"""The weather from free sources, as short lines that read well aloud.

The forecast and the town's position come from Open-Meteo (the whole world). Official warnings
come from Bright Sky, which passes on those of the German Weather Service, and from the US
National Weather Service. For any other country it is said that no warnings were asked for.

What goes out is the name of a town and the middle of it, rounded. House numbers and what can be
told to be a street are taken off before anything is sent (:func:`town_of`).
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, tzinfo
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from nanomuse import __version__
from nanomuse.logger import logger
from nanomuse.private import keep_private
from nanomuse.weather_words import WORDS, sky

if TYPE_CHECKING:
    from nanomuse.config import WeatherSettings

# names the program, never the person who asks
USER_AGENT = f"nanoMuse/{__version__}"
TIMEOUT_S = 15.0
PAUSE_S = 1.0  # before the one more try
MAX_DAYS = 14
MAX_WARNINGS = 6
PLACE_FILE = "weather-place.json"

OPEN_METEO = "https://open-meteo.com/"
GEONAMES = "https://www.geonames.org/"
DWD = "https://www.dwd.de/"
BRIGHT_SKY = "https://brightsky.dev/"
NWS = "https://www.weather.gov/"

_GERMAN_ZONES = ("Europe/Berlin", "Europe/Busingen")
_US_ZONES = (
    *("America/New_York", "America/Detroit", "America/Chicago", "America/Menominee"),
    *("America/Denver", "America/Boise", "America/Phoenix", "America/Los_Angeles"),
    *("America/Anchorage", "America/Juneau", "America/Sitka", "America/Metlakatla"),
    *("America/Yakutat", "America/Nome", "America/Adak", "Pacific/Honolulu"),
    *("America/Kentucky/", "America/Indiana/", "America/North_Dakota/"),
)
_SEVERITY = ("extreme", "severe", "moderate", "minor")

# streets that are one word with their name: Rosenweg, Lindenallee, Kerkstraat, Storgatan
_JOINED = (
    r"(?:stra(?:ß|ss)e|str\.|str|weg|allee|gasse|platz|chaussee|promenade|damm|ufer|stieg|pfad"
    r"|straat|laan|plein|gracht|gatan|gata|gade|vägen|veien|vej)"
)
_STREET = re.compile(
    r"\d"
    rf"|{_JOINED}$"
    r"|(?:\bstreet|\bst\.|\w\s+st|\broad|\brd\.?|\bavenue|\bave\.?|\bboulevard|\bblvd\.?|\blane"
    r"|\w\s+ln\.?|\bdrive|\w\s+dr\.?|\w\s+(?:court|crescent|highway|hwy\.?))$"
    # the word for a street comes first in these, and something has to follow it
    r"|^(?:rue|avenue|boulevard|chemin|impasse|allée|quai|place|route|ruelle"
    r"|calle|avenida|avda\.?|paseo|plaza|plaça|carrer|camino|via|viale|piazza|piazzale|corso"
    r"|vicolo|rua|travessa|praça|ulica|ul\.|улица|ул\.|проспект|переулок)\s+\w"
    r"|\s(?:улица|проспект|переулок|ulica)$"
    r"|(?:[路街巷弄号號]|大道|胡同|通り|丁目|番地)$",
    re.IGNORECASE,
)
# a town that is told apart by a road: Bensheim an der Bergstraße, Neuhaus am Rennweg
_BY_THE_ROAD = re.compile(
    rf"^(?P<town>[^\W\d]\D*?)\s+(?P<road>(?:an der|am|an dem|a\.\s?d\.)\s+(?:[^\W\d]+\s+)?"
    rf"[^\W\d]*{_JOINED})(?:\s+(?P<more>[^\W\d]\D+))?$",
    re.IGNORECASE,
)
_ROAD = re.compile(r"^(an der|am|an dem|a\.\s?d\.)\s", re.IGNORECASE)
# "Hauptstr. 5 Kassel": a street and its town without a comma
_STREET_FIRST = re.compile(
    rf"^\D*?{_JOINED}\s+(?:\d+\s*(?:[a-z]\b)?\s*)?"
    r"(?:\d{4,5}\s+)?(?=[^\W\d]{2})",
    re.IGNORECASE,
)
_POSTCODE = re.compile(r"^(?:[A-Za-z]{1,2}-)?\d{4,6}\s+(?=\D)|\s+\d{5}(?:-\d{4})?$")
_POSITION = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*[,;\s]\s*(-?\d{1,3}(?:\.\d+)?)\s*$")


# the languages a town is looked up in when the person's own did not settle it
_ASKED_IN = ("en", "de", "fr", "es", "it")
_ALIAS = {"usa": "us", "uk": "gb"}


def _known(place: Place) -> list[str]:
    return [h for h in (place.region, place.country_code) if h]


def _score(
    row: dict[str, Any],
    name: str,
    want: list[str],
    countries: dict[str, set[str]],
    road: str = "",
) -> tuple[int, ...]:
    """How well a row of the place search fits: what was added to the name, then whether it is
    a town people live in that has this name or was put first, then the name, then the road it
    is told apart by, then its size."""
    keys = ("country", "country_code", "admin1", "admin2", "admin3", "admin4")
    has = {str(row.get(k) or "").casefold() for k in keys} - {""}
    has |= countries.get(str(row.get("country_code") or ""), set())
    fits = sum(any(w == h or (len(w) > 3 and w in h) for h in has) for w in want)
    people = row.get("population")
    size = people if isinstance(people, int) else 0
    # "Frankfurt" is also Frankfurt am Main, "Berg" is not Bergen
    named = rf"{re.escape(name)}(?!\w)"
    same = re.match(named, str(row.get("name") or ""), re.IGNORECASE) is not None
    # an island or a mountain has nobody counted and is meant all the same
    real = size > 0 or str(row.get("feature_code") or "").startswith(("ISL", "MT", "ADM", "RGN"))
    by_road = bool(road) and road.casefold() in str(row.get("name") or "").casefold()
    return fits, int(real and (same or bool(row.get("first")))), int(same), int(by_road), size


class WeatherError(Exception):
    """A sentence for the agent: what is missing or did not answer."""


@dataclass(frozen=True)
class Place:
    """Somewhere to ask about. A named one gets its position from :meth:`Weather.find`."""

    name: str = ""
    region: str = ""
    country: str = ""
    country_code: str = ""
    zone: str = ""
    lat: float | None = None
    lon: float | None = None
    # the other towns of that name, where it is not certain that this one was meant
    unsure: str = ""

    def said(self, comma: str = ", ") -> str:
        parts = [self.name, self.region, self.country]
        named = [p for i, p in enumerate(parts) if p and p not in parts[:i]]
        return comma.join(named) or f"{self.lat}, {self.lon}"


def town_of(text: str) -> tuple[str, list[str]]:
    """The town in what was written, and what narrows it down (a region, a country). Streets,
    house numbers and post codes are left out, so they never reach a service. The road a town
    is told apart by ("am Rennweg") comes with the rest and is only compared here."""
    kept: list[str] = []
    for part in re.split(r"[,;\n()，；、（）]", text):
        part = _POSTCODE.sub("", part.strip()).strip()
        named = _BY_THE_ROAD.match(part)
        if named and not _STREET.search(named["town"]):
            kept += [named["town"], named["road"], named["more"] or ""]
            continue
        part = _STREET_FIRST.sub("", part)
        if not _STREET.search(part):
            kept.append(part)
    kept = [p[:80] for p in kept if p]
    while kept and _ROAD.match(kept[0]):
        kept.pop(0)
    return (kept[0], kept[1:5]) if kept else ("", [])


def position_of(text: str) -> Place | None:
    """``"53.5512, 9.9937"`` as a place some ten kilometres wide."""
    found = _POSITION.match(text)
    if not found:
        return None
    return _rough(float(found[1]), float(found[2]))


def _rough(lat: float, lon: float) -> Place | None:
    if not (math.isfinite(lat) and math.isfinite(lon)) or abs(lat) > 90 or abs(lon) > 180:
        return None
    return Place(lat=round(lat, 1), lon=round(lon, 1))


class LastPlace:
    """The town the person's phone was last in, in a small private file: its name, region and
    country and the day. Of a spot without a name, the rounded position. Never the address."""

    def __init__(self, path: Path):
        self.path = path

    def note(self, output: str) -> None:
        """Take the town out of what ``apple-location current`` printed."""
        try:
            data = json.loads(output)
            data = data.get("data", data)
            address = data.get("address") or {}
            place = Place(
                name=str(address.get("locality") or "")[:80],
                region=str(address.get("administrative_area") or "")[:80],
                country_code=str(address.get("country_code") or "")[:2].upper(),
            )
            if not place.name:
                rough = _rough(float(data["latitude"]), float(data["longitude"]))
                if rough is None:
                    return
                place = rough
        except (ValueError, TypeError, KeyError, AttributeError):
            return
        kept = {k: v for k, v in asdict(place).items() if v not in ("", None)}
        kept["day"] = date.today().isoformat()
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.touch(mode=0o600)
            keep_private(tmp)
            tmp.write_text(json.dumps(kept, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            logger.warning("the last place could not be kept: {}", exc)

    def read(self) -> tuple[Place, str] | None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            day = str(data.pop("day", ""))
            return Place(**data), day
        except (OSError, ValueError, TypeError, AttributeError):
            return None


@dataclass
class Warnings:
    """What a warning service said. ``source`` is empty where there is none to ask."""

    source: str = ""
    link: str = ""
    failed: bool = False
    items: list[dict[str, Any]] | None = None


class Weather:
    def __init__(
        self, settings: WeatherSettings, transport: httpx.AsyncBaseTransport | None = None
    ):
        self.settings = settings
        self.transport = transport

    def hosts(self) -> list[str]:
        """Every host a call may ask, for the approval and the log."""
        s = self.settings
        urls = (s.geocoding_url, s.forecast_url, s.warnings_de_url, s.warnings_us_url)
        return list(dict.fromkeys(h for u in urls if (h := urlsplit(u).hostname)))

    async def _get(self, base: str, path: str, params: dict[str, Any]) -> httpx.Response:
        """One GET of an address from the settings; asked once more when it did not answer."""
        host = urlsplit(base).hostname or base
        async with httpx.AsyncClient(
            timeout=TIMEOUT_S, headers={"User-Agent": USER_AGENT}, transport=self.transport
        ) as client:
            for last in (False, True):
                try:
                    answer = await client.get(base + path, params=params)
                except httpx.HTTPError as exc:
                    if last:
                        raise WeatherError(f"{host} did not answer") from exc
                else:
                    if answer.status_code < 500 or last:
                        break
                await asyncio.sleep(PAUSE_S)
        if answer.status_code == 429:
            raise WeatherError(f"{host} has had too many requests from here for now")
        if answer.status_code >= 500 or answer.is_redirect:
            raise WeatherError(f"{host} answered with HTTP {answer.status_code}")
        return answer

    @staticmethod
    def _json(answer: httpx.Response) -> dict[str, Any]:
        host = answer.request.url.host
        if answer.status_code != 200:
            raise WeatherError(f"{host} answered with HTTP {answer.status_code}")
        try:
            data = answer.json()
        except ValueError as exc:
            raise WeatherError(f"{host} sent something unreadable") from exc
        if not isinstance(data, dict):
            raise WeatherError(f"{host} sent something unreadable")
        return data

    # ------------------------------------------------------------------ where
    async def find(self, place: Place, hints: list[str], language: str) -> Place:
        """The town of that name, the one that fits best to what else was said of it.

        Where the first part of an address is no town that fits ("Unter den Linden, Berlin"),
        one of the next parts is taken when it is a bigger town."""
        road = next((h for h in hints if _ROAD.match(h)), "")
        hints = [h for h in hints if not _ROAD.match(h)]
        want = hints or _known(place)
        best = await self._best(place.name, want, language, road)
        settled = best is not None and best[0] >= (len(want), 1)
        for i, part in enumerate([] if settled else hints):
            other = await self._best(part, hints[i + 1 :], language, towns=True)
            # (fits, a town of that name, the name itself, its road, people)
            if other and other[0][1] and (best is None or other[0][-1] > best[0][-1]):
                best, want, road = other, hints[i + 1 :], ""
                break
        if best is None:
            raise WeatherError(
                f"no town called {place.name!r} was found; try its usual name or a bigger town "
                "nearby"
            )
        score, row, rows = best
        unsure = ""
        # several of that name, and the road did not tell which
        alike = [r for r in rows if r.get("name") == row.get("name") and r.get("population")]
        vague = bool(road) and not want and not score[3] and len({r.get("id") for r in alike}) > 1
        if vague or ((hints or not place.country_code) and score < (len(want), 1)):
            chosen = self._place(row)
            others = dict.fromkeys(self._place(r).said() for r in rows)
            unsure = "; ".join([o for o in others if o != chosen.said()][:4])
        return self._place(row, unsure)

    async def _best(
        self, name: str, hints: list[str], language: str, road: str = "", towns: bool = False
    ) -> tuple[tuple[int, ...], dict[str, Any], list[dict[str, Any]]] | None:
        """The row that fits best, its score and all rows.

        The service knows a town by its names in one language at a time, so "Wien" is asked in
        more than one before a hamlet of that name is taken for it."""
        want = [_ALIAS.get(h.casefold(), h.casefold()) for h in hints]
        # the one that is meant may be far down the list: there are many of the name Neustadt
        count = 100 if want or road else 10
        rows: list[dict[str, Any]] = []
        countries: dict[str, set[str]] = {}
        ways = list(dict.fromkeys((language, *_ASKED_IN)))
        best: tuple[tuple[int, ...], dict[str, Any]] | None = None
        # "Neuhaus am" finds Neuhaus am Rennweg, which "Neuhaus" does not; the road stays here
        by = f"{name} {near[1]}" if (near := _ROAD.match(road)) else ""
        for some in ([ways[0]], ways[1:]):
            asked = [self._search(name, w, count) for w in some]
            if by and some[0] == language:
                asked.append(self._search(by, language, count, first=False))
            for found in await asyncio.gather(*asked):
                for row in found:
                    code = str(row.get("country_code") or "")
                    countries.setdefault(code, set()).add(str(row.get("country") or "").casefold())
                    if not towns or str(row.get("feature_code") or "PPL").startswith("PPL"):
                        rows.append(row)
            for row in rows:
                score = _score(row, name, want, countries, road)
                if best is None or score > best[0]:
                    best = score, row
            if best is not None and best[0] >= (len(want), 1):
                break
        return (*best, rows) if best else None

    async def _search(
        self, name: str, language: str, count: int, first: bool = True
    ) -> list[dict[str, Any]]:
        params = {"name": name, "count": count, "language": language, "format": "json"}
        data = self._json(await self._get(self.settings.geocoding_url, "/v1/search", params))
        rows = [r for r in data.get("results") or [] if isinstance(r, dict)]
        for i, row in enumerate(rows):
            row["first"] = first and i == 0
        # a whole country has no weather of its own
        return [r for r in rows if not str(r.get("feature_code") or "").startswith("PCL")]

    @staticmethod
    def _place(row: dict[str, Any], unsure: str = "") -> Place:
        try:
            # the middle of a town, to about a kilometre: warnings go by municipality
            lat, lon = round(float(row["latitude"]), 2), round(float(row["longitude"]), 2)
        except (KeyError, TypeError, ValueError) as exc:
            raise WeatherError("the place search sent something unreadable") from exc
        return Place(
            name=str(row.get("name") or ""),
            region=str(row.get("admin1") or ""),
            country=str(row.get("country") or ""),
            country_code=str(row.get("country_code") or ""),
            zone=str(row.get("timezone") or ""),
            lat=lat,
            lon=lon,
            unsure=unsure,
        )

    # ------------------------------------------------------------------ what
    async def forecast(self, place: Place, days: int, imperial: bool) -> dict[str, Any]:
        params: dict[str, Any] = {
            "latitude": place.lat,
            "longitude": place.lon,
            "timezone": "auto",
            "forecast_days": days,
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,"
            "wind_gusts_10m",
            "hourly": "temperature_2m,weather_code,precipitation_probability,precipitation,"
            "wind_gusts_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,"
            "precipitation_probability_max,wind_gusts_10m_max,sunrise,sunset",
        }
        if imperial:
            params |= {
                "temperature_unit": "fahrenheit",
                "wind_speed_unit": "mph",
                "precipitation_unit": "inch",
            }
        return self._json(await self._get(self.settings.forecast_url, "/v1/forecast", params))

    async def warnings(self, place: Place, language: str) -> Warnings:
        code = place.country_code
        # without a country (a bare position) the time zone says it
        german = code == "DE" or (not code and place.zone in _GERMAN_ZONES)
        american = code == "US" or (not code and place.zone.startswith(_US_ZONES))
        s = self.settings
        try:
            if german and s.warnings_de_url:
                return await self._german(place, language)
            if american and s.warnings_us_url:
                return await self._american(place)
        except WeatherError as exc:
            logger.info("weather warnings: {}", exc)
            return Warnings(source="dwd" if german else "nws", failed=True)
        return Warnings()

    async def _german(self, place: Place, language: str) -> Warnings:
        at = {"lat": place.lat, "lon": place.lon}
        answer = await self._get(self.settings.warnings_de_url, "/alerts", at)
        if answer.status_code == 404:
            return Warnings()  # just across the border, or out at sea
        tongue = "de" if language == "de" else "en"
        items = []
        for row in self._rows(self._json(answer), "alerts"):
            if str(row.get("status") or "actual").lower() != "actual":
                continue
            items.append(
                {
                    "title": row.get(f"headline_{tongue}") or row.get(f"event_{tongue}"),
                    "text": row.get(f"description_{tongue}"),
                    "advice": row.get(f"instruction_{tongue}"),
                    "severity": row.get("severity"),
                    "start": row.get("onset") or row.get("effective"),
                    "end": row.get("expires"),
                }
            )
        return Warnings("dwd", DWD, items=_in_force(items))

    async def _american(self, place: Place) -> Warnings:
        at = {"point": f"{place.lat},{place.lon}"}
        answer = await self._get(self.settings.warnings_us_url, "/alerts/active", at)
        if answer.status_code in (400, 404):
            return Warnings()
        items = []
        for feature in self._rows(self._json(answer), "features"):
            row = feature.get("properties")
            if not isinstance(row, dict) or row.get("status") != "Actual":
                continue
            items.append(
                {
                    "title": row.get("event"),
                    "text": row.get("description"),
                    "advice": row.get("instruction"),
                    "severity": row.get("severity"),
                    "start": row.get("onset") or row.get("effective"),
                    "end": row.get("ends") or row.get("expires"),
                }
            )
        return Warnings("nws", NWS, items=_in_force(items))

    @staticmethod
    def _rows(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
        rows = data.get(key)
        if not isinstance(rows, list):
            # "no warnings" is only said when the service said it
            raise WeatherError("the warning service sent something unreadable")
        return [r for r in rows if isinstance(r, dict)]


def _moment(value: Any) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _in_force(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The ones that are not over, the gravest first, the same one once."""
    now = datetime.now(UTC)
    seen, kept = set(), []
    for item in items:
        item["start"], item["end"] = _moment(item["start"]), _moment(item["end"])
        key = (item["title"], item["start"], item["end"])
        if key in seen or (item["end"] is not None and item["end"] <= now):
            continue
        seen.add(key)
        item["severity"] = str(item["severity"] or "").lower()
        kept.append(item)

    def grave(item: dict[str, Any]) -> tuple[int, datetime]:
        level = item["severity"]
        rank = _SEVERITY.index(level) if level in _SEVERITY else len(_SEVERITY)
        return rank, item["start"] or now

    return sorted(kept, key=grave)


def zone_of(name: str) -> tzinfo:
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError, OSError):
        return UTC


# ------------------------------------------------------------------ the lines
class Report:
    """The answer of the services as lines in the person's language."""

    def __init__(self, language: str, imperial: bool):
        self.w = WORDS.get(language, WORDS["en"])
        self.language = language if language in WORDS else "en"
        self.degree, self.speed = ("°F", "mph") if imperial else ("°C", "km/h")
        self.windy = 25 if imperial else 40
        self.amount, self.digits = ("in", 2) if imperial else ("mm", 1)

    def _n(self, value: Any, digits: int = 0) -> str:
        said = f"{float(value):.{digits}f}"
        if digits:
            said = said.rstrip("0").rstrip(".")
        said = "0" if said == "-0" else said
        return said.replace(".", ",") if self.language == "de" else said

    def _day(self, day: date) -> str:
        name = self.w["weekdays"].split()[day.weekday()]
        return self.w["date"].format(weekday=name, day=day.day, month=day.month, name=f"{day:%B}")

    def now(self, data: dict[str, Any]) -> str:
        c = data.get("current") or {}
        if c.get("temperature_2m") is None:
            return ""
        bits = [f"{self._n(c['temperature_2m'])} {self.degree}"]
        if c.get("apparent_temperature") is not None:
            feels = self._n(c["apparent_temperature"])
            bits.append(self.w["feels"].format(t=f"{feels} {self.degree}"))
        bits.append(sky(self.language, c.get("weather_code")))
        if c.get("wind_speed_10m") is not None:
            bits.append(self.w["wind"].format(v=f"{self._n(c['wind_speed_10m'])} {self.speed}"))
        if c.get("wind_gusts_10m") is not None:
            bits.append(self._gusts(c["wind_gusts_10m"]))
        return self.w["now"] + self._join(bits)

    def _gusts(self, value: Any) -> str:
        return self.w["gusts"].format(v=f"{self._n(value)} {self.speed}")

    def _wet(self, chance: Any, amount: Any) -> list[str]:
        bits = []
        if chance is not None and (chance >= 5 or amount):
            bits.append(self.w["chance"].format(p=self._n(chance)))
        if amount:
            bits.append(f"{self._n(amount, self.digits)} {self.amount}")
        return bits

    def _join(self, bits: list[str]) -> str:
        return self.w["comma"].join(b for b in bits if b) + self.w["stop"]

    def _span(self, low: Any, high: Any) -> str:
        a, b = self._n(low), self._n(high)
        said = a if a == b else self.w["to"].format(a=a, b=b)
        return f"{said} {self.degree}"

    def days(self, data: dict[str, Any], hourly: bool) -> list[str]:
        daily = data.get("daily") or {}
        now = str((data.get("current") or {}).get("time") or "")
        lines = []
        for i, day in enumerate(daily.get("time") or []):

            def at(key: str, i: int = i) -> Any:
                values = daily.get(key) or []
                return values[i] if i < len(values) else None

            named = self._day(date.fromisoformat(day))
            if i < 2:
                named = self.w["today" if i == 0 else "tomorrow"] + self.w["comma"] + named
            bits = [sky(self.language, at("weather_code"))]
            if at("temperature_2m_min") is not None and at("temperature_2m_max") is not None:
                bits.append(self._span(at("temperature_2m_min"), at("temperature_2m_max")))
            bits += self._wet(at("precipitation_probability_max"), at("precipitation_sum"))
            if at("wind_gusts_10m_max") is not None:
                bits.append(self._gusts(at("wind_gusts_10m_max")))
            if i < 2 and at("sunrise") and at("sunset"):
                bits.append(
                    self.w["sun"].format(up=str(at("sunrise"))[11:], down=str(at("sunset"))[11:])
                )
            lines.append(named + self.w["colon"] + self._join(bits))
            if i < 2:
                lines += self._hours(data, day, now, hourly)
        return lines

    def _hours(self, data: dict[str, Any], day: str, now: str, single: bool) -> list[str]:
        """The rest of a day, by the hour or in four parts."""
        hours = data.get("hourly") or {}
        times = hours.get("time") or []
        rows: dict[str, list[int]] = {}
        for i, time in enumerate(times):
            if not time.startswith(day) or (now and time[:13] < now[:13]):
                continue
            part = "night morning afternoon evening".split()[int(time[11:13]) // 6]
            rows.setdefault(time[11:16] if single else self.w[part], []).append(i)

        def of(key: str, at: list[int]) -> list[Any]:
            values = hours.get(key) or []
            return [values[i] for i in at if i < len(values) and values[i] is not None]

        lines = []
        for name, at in rows.items():
            degrees = of("temperature_2m", at)
            if not degrees:
                continue
            chance, amount = of("precipitation_probability", at), of("precipitation", at)
            gusts = of("wind_gusts_10m", at)
            bits = [
                sky(self.language, max(of("weather_code", at), default=None)),
                self._span(min(degrees), max(degrees)),
                *self._wet(max(chance, default=None), sum(amount)),
                self._gusts(max(gusts)) if gusts and max(gusts) >= self.windy else "",
            ]
            lines.append(name + self.w["colon"] + self._join(bits))
        return lines

    def warned(self, warnings: Warnings, zone: str) -> list[str]:
        if not warnings.source:
            return [self.w["no_source"]]
        source = self.w[warnings.source]
        if warnings.failed:
            return [self.w["failed"].format(source=source)]
        items = warnings.items or []
        if not items:
            return [self.w["none"].format(source=source)]
        tz = zone_of(zone)
        lines = [self.w["warnings"].format(n=len(items), source=source)]
        for item in items[:MAX_WARNINGS]:
            start, end = (self._time(item[k], tz) for k in ("start", "end"))
            head = self._join(
                [
                    " ".join(str(item["title"] or "").split()),
                    self.w.get(item["severity"], ""),
                    self.w["from"].format(t=start) if start else "",
                    self.w["until"].format(t=end) if end else "",
                ]
            )
            lines.append(" ".join([head, _short(item["text"], 500), _short(item["advice"], 300)]))
            lines[-1] = lines[-1].strip()
        if len(items) > MAX_WARNINGS:
            lines.append(self.w["more"].format(n=len(items) - MAX_WARNINGS))
        return lines

    def _time(self, at: datetime | None, tz: tzinfo) -> str:
        if at is None:
            return ""
        here = at.astimezone(tz)
        zone = " UTC" if tz is UTC else ""
        return self.w["at"].format(day=self._day(here.date()), time=f"{here:%H:%M}{zone}")


def _short(text: Any, limit: int) -> str:
    said = " ".join(str(text or "").split())
    return said if len(said) <= limit else said[:limit].rsplit(" ", 1)[0] + " …"


__all__ = [
    "MAX_DAYS",
    "PLACE_FILE",
    "LastPlace",
    "Place",
    "Report",
    "Warnings",
    "Weather",
    "WeatherError",
    "position_of",
    "town_of",
    "zone_of",
]
