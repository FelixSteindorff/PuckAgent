"""``weather``: the forecast and official warnings of a town (nanomuse/weather.py)."""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from nanomuse import weather as wx
from nanomuse.config import SentinelSettings, Settings, WeatherSettings
from nanomuse.llm import MockLLM
from nanomuse.permissions import Kind
from nanomuse.schema import LLMResponse
from nanomuse.sentinel.policy import Decision, Policy
from nanomuse.server import create_app
from nanomuse.server.service import MuseService
from nanomuse.tools.weather import WeatherTool, language_code
from nanomuse.weather_words import _SKY, WORDS
from tests.test_server import events_of, tc, wait_idle

HAMBURG = {
    "name": "Hamburg",
    "latitude": 53.55073,
    "longitude": 9.99302,
    "feature_code": "PPLA",
    "country_code": "DE",
    "country": "Deutschland",
    "admin1": "Hamburg",
    "timezone": "Europe/Berlin",
    "population": 1973896,
}
PORTLAND = {
    "name": "Portland",
    "latitude": 45.52345,
    "longitude": -122.67621,
    "feature_code": "PPLA2",
    "country_code": "US",
    "country": "United States",
    "admin1": "Oregon",
    "timezone": "America/Los_Angeles",
    "population": 652503,
}
MAINE = PORTLAND | {"latitude": 43.66, "longitude": -70.26, "admin1": "Maine", "population": 68408}
ACCRA = HAMBURG | {"name": "Accra", "country_code": "GH", "country": "Ghana", "admin1": "Accra"}


def sky(zone: str = "Europe/Berlin") -> dict[str, Any]:
    days = [date(2026, 12, 31) + timedelta(days=n) for n in range(3)]
    hours = [f"{d}T{h:02}:00" for d in days for h in range(24)]
    n = len(hours)
    return {
        "timezone": zone,
        "current": {
            "time": "2026-12-31T10:15",
            "temperature_2m": -0.3,
            "apparent_temperature": -4.6,
            "weather_code": 3,
            "wind_speed_10m": 11.3,
            "wind_gusts_10m": 32.8,
        },
        "hourly": {
            "time": hours,
            "temperature_2m": [float(h % 24) for h in range(n)],
            "weather_code": [61 if h == 14 else 3 for h in range(n)],
            "precipitation_probability": [80 if h == 14 else 0 for h in range(n)],
            "precipitation": [1.25 if h == 14 else 0.0 for h in range(n)],
            "wind_gusts_10m": [55.0 if h == 14 else 10.0 for h in range(n)],
        },
        "daily": {
            "time": [str(d) for d in days],
            "weather_code": [61, 3, 0],
            "temperature_2m_max": [6.2, 5.0, 4.0],
            "temperature_2m_min": [2.4, 1.0, 4.0],
            "precipitation_sum": [1.25, 0.0, 0.0],
            "precipitation_probability_max": [80, 0, 0],
            "wind_gusts_10m_max": [55.0, 10.0, 10.0],
            "sunrise": [f"{d}T08:36" for d in days],
            "sunset": [f"{d}T16:10" for d in days],
        },
    }


def alert(title: str, severity: str, ends_in: int, **more: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    return {
        "status": "actual",
        "severity": severity,
        "onset": (now - timedelta(hours=1)).isoformat(),
        "expires": (now + timedelta(hours=ends_in)).isoformat(),
        "headline_de": f"Amtliche WARNUNG vor {title}",
        "headline_en": f"Official WARNING of {title}",
        "description_de": "Es treten\nBöen auf.",
        "description_en": "Gusts are\nexpected.",
        "instruction_de": "Gegenstände sichern.",
        "instruction_en": "Secure loose objects.",
    } | more


class Services:
    """The four services; every request is kept, an answer may be a status."""

    def __init__(self, **answers: Any):
        self.answers = {
            "geocoding-api.open-meteo.com": [HAMBURG],
            "api.open-meteo.com": sky(),
            "api.brightsky.dev": {"alerts": []},
            "api.weather.gov": {"features": []},
        } | {k.replace("_", "."): v for k, v in answers.items()}
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        answer = self.answers[request.url.host]
        if isinstance(answer, int):
            return httpx.Response(answer, json={"detail": "no"})
        if isinstance(answer, list):
            answer = {"results": answer}
        return httpx.Response(200, json=answer)

    def asked(self) -> list[str]:
        return [r.url.host for r in self.seen]


def tool(
    tmp_path: Path, services: Services, tag: str = "en", screens: str = "", **settings: Any
) -> WeatherTool:
    return WeatherTool(
        weather=wx.Weather(WeatherSettings(**settings), httpx.MockTransport(services)),
        last=wx.LastPlace(tmp_path / wx.PLACE_FILE),
        locale=lambda: (tag, screens),
    )


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wx, "PAUSE_S", 0)


async def test_a_town_in_lines_that_read_well(tmp_path: Path) -> None:
    services = Services()
    r = await tool(tmp_path, services, "de").execute(place="Hamburg", days=3)
    lines = r.output.splitlines()
    assert lines[0].startswith("Wetter für Hamburg, Deutschland, ")
    assert lines[1] == "Amtliche Warnungen vom Deutschen Wetterdienst: keine."
    assert lines[2] == "Jetzt: 0 °C, gefühlt -5 °C, bedeckt, Wind 11 km/h, Böen bis 33 km/h."
    assert lines[3].startswith("Heute, Donnerstag, 31.12.: leichter Regen, 2 bis 6 °C, ")
    assert "zu 80 % wahrscheinlich, 1,2 mm, Böen bis 55 km/h" in lines[3]
    # what is over is not told; a calm part of the day is one short line
    assert lines[4] == "Vormittags: bedeckt, 10 bis 11 °C."
    assert lines[5].startswith("Nachmittags: leichter Regen") and "55 km/h" in lines[5]
    assert "Samstag, 2.1.: klar, 4 °C, Böen bis 10 km/h." in lines
    assert "Weather data by Open-Meteo.com" in lines[-1] and "Wetterdienst" in lines[-1]
    # nothing drawn, nothing a screen reader stumbles over
    assert not set("|*#•→–—") & set(r.output)


async def test_only_the_rounded_middle_of_the_town_goes_out(tmp_path: Path) -> None:
    services = Services()
    await tool(tmp_path, services).execute(place="Musterstraße 12a, 20095 Hamburg, Deutschland")
    sent = " ".join(str(r.url) for r in services.seen)
    assert services.seen[0].url.params["name"] == "Hamburg"
    assert "Muster" not in sent and "20095" not in sent and "12a" not in sent
    assert "53.55&" in sent and "53.55073" not in sent
    assert {r.headers["user-agent"] for r in services.seen} == {wx.USER_AGENT}


@pytest.mark.parametrize(
    ("text", "town", "hints"),
    [
        ("Portland, Maine", "Portland", ["Maine"]),
        ("D-20095 Hamburg", "Hamburg", []),
        ("Portland, Maine 04101", "Portland", ["Maine"]),
        ("5 Rue Haute, Paris (France)", "Paris", ["France"]),
        ("Hauptstr. 4", "", []),
        ("20095", "", []),
        ("北京市海淀区中关村大街27号", "", []),
        ("Frankfurt am Main", "Frankfurt am Main", []),
        ("Rosenweg, Marburg", "Marburg", []),
        ("Marktplatz, Lorsch", "Lorsch", []),
        ("Lindenallee, Köln", "Köln", []),
        ("Hauptstr. Kassel", "Kassel", []),
        ("Hauptstraße 5a 34117 Kassel, Hessen", "Kassel", ["Hessen"]),
        ("Rosenweg", "", []),
        ("Main St, Springfield, Illinois", "Springfield", ["Illinois"]),
        ("Rue de Rivoli, Paris", "Paris", []),
        ("Calle Mayor, Madrid", "Madrid", []),
        ("Via Roma, Torino", "Torino", []),
        ("Kerkstraat, Utrecht", "Utrecht", []),
        ("Storgatan, Umeå", "Umeå", []),
        ("улица Ленина, Казань", "Казань", []),
        ("南京路，上海", "上海", []),
        # towns that only look like it
        ("Neustadt an der Weinstraße", "Neustadt", ["an der Weinstraße"]),
        ("Bensheim an der Bergstraße", "Bensheim", ["an der Bergstraße"]),
        ("Neuhaus am Rennweg", "Neuhaus", ["am Rennweg"]),
        ("Alsbach an der Bergstraße, Hessen", "Alsbach", ["an der Bergstraße", "Hessen"]),
        ("Bensheim an der Bergstraße Hessen", "Bensheim", ["an der Bergstraße", "Hessen"]),
        ("An der Bergstraße, Bensheim", "Bensheim", []),
        ("Haus am Rosenweg 5 Marburg", "Marburg", []),
        ("St. Gallen", "St. Gallen", []),
        ("Paris, Texas", "Paris", ["Texas"]),
        ("Frankfurt (Oder)", "Frankfurt", ["Oder"]),
        ("Viareggio", "Viareggio", []),
        ("Silver Spring, Maryland", "Silver Spring", ["Maryland"]),
        ("Straßburg", "Straßburg", []),
        ("Norwegen", "Norwegen", []),
    ],
)
def test_the_town_in_an_address(text: str, town: str, hints: list[str]) -> None:
    assert wx.town_of(text) == (town, hints)


async def test_a_street_alone_is_asked_about_nowhere(tmp_path: Path) -> None:
    services = Services()
    r = await tool(tmp_path, services).execute(place="Hauptstraße")
    assert "name the town" in (r.error or "") and services.seen == []


async def test_a_position_is_made_coarse(tmp_path: Path) -> None:
    services = Services()
    r = await tool(tmp_path, services).execute(place="53.55073, 9.99302")
    params = services.seen[0].url.params
    assert (params["latitude"], params["longitude"]) == ("53.6", "10.0")
    # the country comes from the time zone, so Germany's warnings are asked for
    assert services.asked() == ["api.open-meteo.com", "api.brightsky.dev"]
    assert "GeoNames" not in r.output
    assert wx.position_of("95, 200") is None


async def test_warnings_the_gravest_first_and_none_that_is_over(tmp_path: Path) -> None:
    rows = [
        alert("WINDBÖEN", "minor", 3),
        alert("NEBEL", "minor", -1),
        alert("ORKAN", "extreme", 5),
        alert("TEST", "severe", 5, status="test"),
    ]
    services = Services(api_brightsky_dev={"alerts": [*rows, dict(rows[2])]})
    lines = (await tool(tmp_path, services, "de").execute(place="Hamburg")).output.splitlines()
    assert lines[1] == "Amtliche Warnungen, 2, vom Deutschen Wetterdienst:"
    assert lines[2].startswith("Amtliche WARNUNG vor ORKAN, extrem, ab ")
    assert lines[2].endswith("Es treten Böen auf. Gegenstände sichern.")
    assert "WINDBÖEN, gering" in lines[3] and "NEBEL" not in "".join(lines)
    english = (await tool(tmp_path, services, "fr").execute(place="Hamburg")).output
    assert "Official WARNING of ORKAN, extreme" in english


@pytest.mark.parametrize("answer", [500, 429, {"nothing": 1}])
async def test_a_silent_warning_service_is_not_an_all_clear(tmp_path: Path, answer: Any) -> None:
    r = await tool(tmp_path, Services(api_brightsky_dev=answer)).execute(place="Hamburg")
    assert "could not be asked, so there may be some" in r.output and not r.error
    assert "none in force" not in r.output and "Now: " in r.output


async def test_warnings_come_without_a_forecast_too(tmp_path: Path) -> None:
    services = Services()
    services.answers["api.open-meteo.com"] = 503
    services.answers["api.brightsky.dev"] = {"alerts": [alert("ORKAN", "extreme", 5)]}
    r = await tool(tmp_path, services).execute(place="Hamburg")
    assert "ORKAN" in r.output and "The forecast could not be read" in r.output
    assert services.asked().count("api.open-meteo.com") == 2  # asked once more
    services.answers["api.brightsky.dev"] = 503
    assert "HTTP 503" in ((await tool(tmp_path, services).execute(place="Hamburg")).error or "")


async def test_the_usa_and_a_country_without_a_source(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    storm = {
        "status": "Actual",
        "event": "Winter Storm Warning",
        "severity": "Severe",
        "onset": now.isoformat(),
        "expires": (now - timedelta(hours=1)).isoformat(),
        "ends": (now + timedelta(hours=9)).isoformat(),
        "description": "Heavy snow.",
        "instruction": None,
    }
    services = Services(api_weather_gov={"features": [{"properties": storm}]})
    services.answers["geocoding-api.open-meteo.com"] = [PORTLAND]
    services.answers["api.open-meteo.com"] = sky("America/Los_Angeles")
    r = await tool(tmp_path, services, "en", "en-US").execute(place="Portland")
    assert "Winter Storm Warning, severe" in r.output and "°F" in r.output
    params = services.seen[1].url.params
    assert params["temperature_unit"] == "fahrenheit"
    assert services.seen[-1].url.params["point"] == "45.52,-122.68"

    services = Services()
    services.answers["geocoding-api.open-meteo.com"] = [ACCRA]
    r = await tool(tmp_path, services).execute(place="Accra")
    assert "there is no source for this place" in r.output
    assert "api.brightsky.dev" not in services.asked() and "api.weather.gov" not in services.asked()
    # across the border the German service knows nothing, which is not "none in force"
    r = await tool(tmp_path, Services(api_brightsky_dev=404)).execute(place="Hamburg")
    assert "there is no source for this place" in r.output


async def test_which_town_of_a_name(tmp_path: Path) -> None:
    services = Services()
    services.answers["geocoding-api.open-meteo.com"] = [PORTLAND, MAINE]
    t = tool(tmp_path, services)
    assert "Portland, Oregon, United States" in (await t.execute(place="Portland")).output
    said = (await t.execute(place="Portland, Maine")).output
    assert "Portland, Maine, United States" in said and "Not certain" not in said
    said = (await t.execute(place="Portland, Atlantis")).output
    assert "Not certain" in said and "Portland, Maine, United States" in said
    services.answers["geocoding-api.open-meteo.com"] = []
    assert "no town called 'Nowhere'" in ((await t.execute(place="Nowhere")).error or "")


class ByName(Services):
    """A place search that knows some names, and gives only as many rows as were asked for."""

    def __init__(self, **towns: list[dict[str, Any]]):
        super().__init__()
        self.towns = towns

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host.startswith("geocoding"):
            params = request.url.params
            rows = self.towns.get(params["name"].replace(" ", "_"), [])
            self.answers[request.url.host] = rows[: int(params["count"])]
        return super().__call__(request)

    def searched(self) -> list[str]:
        return [r.url.params["name"] for r in self.seen if r.url.host.startswith("geocoding")]


async def test_a_street_before_the_town_stays_here(tmp_path: Path) -> None:
    services = ByName(Hamburg=[HAMBURG])
    r = await tool(tmp_path, services).execute(place="Rosenweg, Hamburg")
    assert "Hamburg" in r.output.splitlines()[0]
    assert services.searched() == ["Hamburg"]
    assert "Rosenweg" not in " ".join(str(q.url) for q in services.seen)


async def test_a_first_part_that_is_no_town_gives_way_to_the_town(tmp_path: Path) -> None:
    # a street nobody can tell from its name, and one that is also a hamlet elsewhere
    hamlet = PORTLAND | {"name": "Rosenhof", "population": 40}
    for street, rows in (("Unter den Linden", []), ("Rosenhof", [hamlet])):
        services = ByName(Hamburg=[HAMBURG], **{street.replace(" ", "_"): rows})
        said = (await tool(tmp_path, services).execute(place=f"{street}, Hamburg")).output
        assert "Hamburg" in said.splitlines()[0] and "Not certain" not in said
    # but what only narrows it down does not take the place of a bigger town
    region = PORTLAND | {"name": "Atlantis", "population": 9_000_000, "feature_code": "ADM1"}
    for other in (region, region | {"population": 12, "feature_code": "PPL"}):
        services = ByName(Portland=[PORTLAND], Atlantis=[other])
        said = (await tool(tmp_path, services).execute(place="Portland, Atlantis")).output
        assert "Portland, Oregon" in said.splitlines()[0]


async def test_a_region_finds_the_town_far_down_the_list(tmp_path: Path) -> None:
    many = [
        HAMBURG | {"name": "Neustadt", "admin1": f"Land {i}", "population": 50_000 - i}
        for i in range(40)
    ]
    meant = HAMBURG | {"name": "Neustadt (Hessen)", "admin1": "Hessen", "population": 9_000}
    services = ByName(Neustadt=[*many, meant])
    said = (await tool(tmp_path, services, "de").execute(place="Neustadt, Hessen")).output
    assert "Neustadt (Hessen)" in said.splitlines()[0]
    assert services.searched() == ["Neustadt"]  # one language was enough


async def test_a_town_told_apart_by_its_road(tmp_path: Path) -> None:
    big = HAMBURG | {"name": "Neuhaus", "admin1": "Bayern", "population": 30_000}
    meant = HAMBURG | {"name": "Neuhaus am Rennweg", "admin1": "Thüringen", "population": 5_000}
    services = ByName(Neuhaus=[big], Neuhaus_am=[meant])
    said = (await tool(tmp_path, services).execute(place="Neuhaus am Rennweg")).output
    assert "Neuhaus am Rennweg" in said.splitlines()[0] and "Not certain" not in said
    assert "Rennweg" not in " ".join(services.searched())
    # of several with that name it is said that it is not certain
    twins = [big | {"id": 1}, big | {"id": 2, "admin1": "Hessen", "population": 9}]
    said = (await tool(tmp_path, ByName(Neuhaus=twins)).execute(place="Neuhaus am Rennweg")).output
    assert "Not certain" in said
    # the place search may know the town without its road
    services = ByName(Alsbach=[HAMBURG | {"name": "Alsbach", "admin1": "Hessen"}], Hessen=[big])
    said = (
        await tool(tmp_path, services).execute(place="Alsbach an der Bergstraße, Hessen")
    ).output
    assert "Alsbach" in said.splitlines()[0] and "Not certain" not in said
    assert services.searched() == ["Alsbach", "Alsbach an der"]
    # a house by a road, and the town after it
    house = PORTLAND | {"name": "Haus", "population": 300}
    twins = [HAMBURG | {"id": 1}, HAMBURG | {"id": 2, "population": 9}]
    said = (
        await tool(tmp_path, ByName(Haus=[house], Hamburg=twins)).execute(
            place="Haus am Rosenweg, Hamburg"
        )
    ).output
    assert "Hamburg" in said.splitlines()[0] and "Not certain" not in said


async def test_a_town_under_its_name_in_another_language(tmp_path: Path) -> None:
    """In English the place search knows Vienna, and under "Wien" a hamlet in Missouri."""
    hamlet = PORTLAND | {"name": "Wien", "admin1": "Missouri", "population": None}
    vienna = HAMBURG | {"name": "Wien", "country_code": "AT", "country": "Österreich"}

    class ByLanguage(Services):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            german = request.url.params.get("language") == "de"
            self.answers["geocoding-api.open-meteo.com"] = [vienna] if german else [hamlet]
            return super().__call__(request)

    r = await tool(tmp_path, ByLanguage()).execute(place="Wien")
    assert "Österreich" in r.output.splitlines()[0]


# ------------------------------------------------------------------ the last known place
def located(**address: Any) -> str:
    data = {"latitude": 53.55073, "longitude": 9.99302, "address": address}
    return json.dumps({"tool": "apple-location", "data": data})


async def test_without_a_place_the_town_of_the_iphone(tmp_path: Path) -> None:
    services = Services()
    t = tool(tmp_path, services)
    r = await t.execute()
    assert "no last place is known" in (r.error or "") and services.seen == []

    t.last.note(
        located(locality="Hamburg", country_code="DE", street="Musterstraße", postal_code="20095")
    )
    kept = t.last.path.read_text(encoding="utf-8")
    assert json.loads(kept) == {
        "name": "Hamburg",
        "country_code": "DE",
        "day": date.today().isoformat(),
    }
    assert os.name == "nt" or t.last.path.stat().st_mode & 0o077 == 0
    r = await t.execute()
    assert "where the iPhone last was" in r.output and date.today().isoformat() in r.output

    t.last.note(located())  # out in the country: a spot ten kilometres wide
    assert json.loads(t.last.path.read_text())["lat"] == 53.6
    for broken in ("", "{}", "[]", "not json", '{"data": {"address": {}}}'):
        t.last.note(broken)
    assert json.loads(t.last.path.read_text())["lat"] == 53.6


# ------------------------------------------------------------------ the rest of Puck
@pytest.mark.parametrize("mode", ["strict", "ask", "auto"])
def test_it_never_asks(tmp_path: Path, mode: str) -> None:
    t = tool(tmp_path, Services())
    policy = Policy(SentinelSettings(mode=mode))
    for args in ({}, {"place": "Hamburg"}):
        a = t.assess(args)
        assert a.kind == Kind.READ and a.reads_private_data is (not args)
        assert "api.brightsky.dev" in (a.egress_target or "")
        # not even after a mail or a file was read
        assert policy.evaluate("weather", args, a, tainted=True).decision == Decision.ALLOW


async def test_own_servers_and_sources_left_out(tmp_path: Path) -> None:
    services = Services()
    services.answers["meteo.home"] = sky()
    own = {"forecast_url": "http://meteo.home/", "warnings_de_url": ""}
    r = await tool(tmp_path, services, **own).execute(place="Hamburg")
    assert "meteo.home" in services.asked() and "api.open-meteo.com" not in services.asked()
    assert "there is no source" in r.output and "api.brightsky.dev" not in services.asked()
    for bad in ({"forecast_url": ""}, {"warnings_de_url": "ftp://x"}):
        with pytest.raises(ValidationError):
            WeatherSettings(**bad)


async def test_the_server_offers_it_in_the_persons_language(settings: Settings) -> None:
    service = MuseService(settings, llm=MockLLM([]))
    t = service.app.tools.get("weather")
    assert isinstance(t, WeatherTool)
    service.threads["main"].agent.ui_language = "de-DE"
    assert t.locale() == ("de-DE", "de-DE")
    service.settings.agent.language = "English"
    assert t.locale() == ("English", "de-DE")

    settings.connectors.weather.enabled = False
    assert "weather" not in MuseService(settings, llm=MockLLM([])).app.tools


def test_a_routine_uses_it_without_a_question(settings: Settings) -> None:
    """On the strictest level, after private data was read, and quiet when the task says so."""
    settings.sentinel.mode = "strict"
    settings.server.token = "secret-token"
    llm = MockLLM(
        [
            LLMResponse(content="", tool_calls=[tc("weather", place="Hamburg")]),
            LLMResponse(content="[quiet] No rain today."),
        ]
    )
    service = MuseService(settings, llm=llm)
    t = service.app.tools.get("weather")
    assert isinstance(t, WeatherTool)
    services = Services()
    t.weather.transport = httpx.MockTransport(services)
    with TestClient(create_app(settings, service)) as client:
        client.headers["Authorization"] = "Bearer secret-token"
        service.app.sentinel.taint("main")
        routine = client.post(
            "/api/reminders",
            json={"text": "Tell me when it rains", "repeat": "daily 07:00", "kind": "task"},
        ).json()
        client.post(f"/api/reminders/{routine['id']}/fire").raise_for_status()
        wait_idle(service)
        assert not events_of(client, kind="approval")
        assert events_of(client, kind="assistant")[-1]["quiet"] is True
    assert services.asked()[-1] == "api.brightsky.dev"
    read = [m.content for m in llm.calls[-1]["messages"] if m.role == "tool"][-1]
    assert "Weather for Hamburg" in str(read)


def test_every_word_in_every_language() -> None:
    for words in WORDS.values():
        assert words.keys() == WORDS["en"].keys() and all(words.values())
    assert all(all(row) for row in _SKY.values())
    named = {"German": "de", "zh-CN": "zh", "中文": "zh", "auto": "en", "": "en", "fr-CA": "fr"}
    assert {k: language_code(k) for k in named} == named
