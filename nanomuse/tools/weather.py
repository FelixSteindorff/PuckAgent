"""``weather``: the forecast and official warnings for a town, without a key or an account."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Any

from pydantic import ConfigDict

from nanomuse import weather as wx
from nanomuse.permissions import Kind
from nanomuse.schema import RiskLevel, ToolResult
from nanomuse.tools.base import BaseTool, CallAssessment, int_arg

# as the services want to be named (docs/configuration.md)
_SOURCES = {
    "dwd": f"Deutscher Wetterdienst ({wx.DWD}), via Bright Sky ({wx.BRIGHT_SKY})",
    "nws": f"US National Weather Service ({wx.NWS})",
}

_NAMED = {
    "deutsch": "de",
    "german": "de",
    "chinese": "zh",
    "中文": "zh",
    "简体": "zh",
    "繁體": "zh",
    "japanese": "ja",
    "日本": "ja",
    "french": "fr",
    "spanish": "es",
    "italian": "it",
    "portuguese": "pt",
    "russian": "ru",
}


def language_code(text: str) -> str:
    """Two letters for a tag or the name of a language, English when it is neither."""
    said = str(text or "").strip().lower()
    for name, code in _NAMED.items():
        if said.startswith(name):
            return code
    return said[:2] if re.fullmatch(r"[a-z]{2}([-_].*)?", said) else "en"


class WeatherTool(BaseTool):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    name: str = "weather"
    description: str = (
        "The weather for a town anywhere in the world: now, the coming days, and the official "
        "warnings where a free source has them (Germany and the USA). Without `place` it is for "
        "the town the user's iPhone was last in, if it ever said."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "place": {
                "type": "string",
                "description": "A town, with its region or country where that is needed.",
            },
            "days": {"type": "integer", "minimum": 1, "maximum": wx.MAX_DAYS},
            "hourly": {"type": "boolean", "description": "Today and tomorrow hour by hour."},
        },
    }
    risk: RiskLevel = RiskLevel.SAFE
    egress: bool = True
    weather: wx.Weather
    last: wx.LastPlace
    # the language to answer in and the tag of the person's screens; set by the server
    locale: Callable[[], tuple[str, str]] = lambda: ("", "")

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        place = str(args.get("place") or "").strip()
        return CallAssessment(
            risk=RiskLevel.SAFE,
            kind=Kind.READ,
            # where the person was is theirs; the weather in a town they named is not
            reads_private_data=not place,
            egress=True,
            egress_target=", ".join(self.weather.hosts()) or None,
            egress_configured=True,  # the addresses come from the settings, not from the model
            summary=f"weather: {place[:120] or 'the last known town'}",
        )

    async def execute(
        self, place: str = "", days: int = 2, hourly: bool = False, **_: Any
    ) -> ToolResult:
        tongue, screens = self.locale()
        language = language_code(tongue)
        units = self.weather.settings.units
        imperial = units == "imperial" or (
            units == "auto" and bool(re.search(r"[-_]US$", screens, re.IGNORECASE))
        )
        try:
            return await self._report(
                str(place or ""),
                int_arg(days, 2, 1, wx.MAX_DAYS),
                str(hourly).lower() == "true",
                language,
                imperial,
            )
        except wx.WeatherError as exc:
            return ToolResult.fail(str(exc))

    async def _where(self, text: str, language: str) -> tuple[wx.Place, str]:
        """The place, and the day the phone was there when it is the last known one."""
        hints: list[str] = []
        day = ""
        if text.strip():
            place = wx.position_of(text)
            if place is None:
                town, hints = wx.town_of(text)
                if not town:
                    raise wx.WeatherError(
                        "name the town, and the country if needed, without a street or a post code"
                    )
                place = wx.Place(name=town)
        else:
            known = self.last.read()
            if known is None:
                raise wx.WeatherError(
                    "no last place is known. Name a town: the one the user lives in if you know "
                    "it, or ask them. `phone_data` location `current` also tells it while Puck is "
                    "open on their iPhone"
                )
            place, day = known
        if place.lat is None:
            place = await self.weather.find(place, hints, language)
        return place, day

    async def _report(
        self, text: str, days: int, hourly: bool, language: str, imperial: bool
    ) -> ToolResult:
        place, day = await self._where(text, language)
        report = wx.Report(language, imperial)
        w = report.w
        data: dict[str, Any] = {}
        trouble = ""
        try:
            data = await self.weather.forecast(place, days, imperial)
        except wx.WeatherError as exc:
            trouble = str(exc)
        place = replace(place, zone=str(data.get("timezone") or place.zone))
        warnings = await self.weather.warnings(place, language)
        if trouble and warnings.items is None:
            raise wx.WeatherError(trouble)

        time = f"{datetime.now(wx.zone_of(place.zone)):%H:%M}"
        lines = [w["title"].format(place=place.said(w["comma"]), time=time)]
        if day:
            lines.append(w["last"].format(day=day))
        if place.unsure:
            lines.append(w["unsure"].format(others=place.unsure))
        lines += report.warned(warnings, place.zone)
        if trouble:
            lines.append(w["no_forecast"].format(why=trouble))
        else:
            lines += [report.now(data), *report.days(data, hourly)]
        names = [] if trouble else [f"Weather data by Open-Meteo.com ({wx.OPEN_METEO})"]
        links = [] if trouble else [wx.OPEN_METEO]
        if place.name:
            names.append(f"GeoNames ({wx.GEONAMES})")
        if warnings.items is not None:
            names.append(_SOURCES[warnings.source])
            links.append(warnings.link)
        lines.append(w["sources"].format(names="; ".join(names)))
        return ToolResult(output="\n".join(line for line in lines if line), links=links)


__all__ = ["WeatherTool", "language_code"]
