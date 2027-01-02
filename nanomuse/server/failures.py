"""What to tell the person when a run dies on an exception.

A chat turn that fails used to surface as ``Something went wrong: APIError: Incorrect API
key provided …`` — the provider's words, about a key the person may never have seen (the
relay's). This module turns the exception into two things: a short **code** the apps can
act on (``allowance``, ``key``, ``network`` …) and one **English sentence** that says what
happened and where to go, which the web app translates with its own dictionary (the
sentence is the key, so the wording here must match ``web/src/i18n/zh-CN.ts``).
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx
import openai

from nanomuse.llm import window

#: a model at home failed, and the one on the internet may not step in for it until the person
#: allows it (``ModelRoles.held_back``). By why it failed; the web app translates the sentences.
HOME_ONLY = "home_only"
_NOT_ASKED = " {other} on the internet could answer, but was not asked: you have not allowed that."
HELD = {
    "away": "{model} at home does not answer right now." + _NOT_ASKED,
    "too_long": "This is too long for {model} at home." + _NOT_ASKED,
    "refused": "{model} at home refused the request." + _NOT_ASKED,
    "gone": "{model} at home is no longer set up." + _NOT_ASKED,
}
_NICHT_GEFRAGT = (
    " {other} im Internet könnte antworten, wurde aber nicht gefragt: Das hast du nicht erlaubt."
)
HELD_DE = {
    "away": "{model} zu Hause antwortet gerade nicht." + _NICHT_GEFRAGT,
    "too_long": "Das ist zu lang für {model} zu Hause." + _NICHT_GEFRAGT,
    "refused": "{model} zu Hause hat die Anfrage abgelehnt." + _NICHT_GEFRAGT,
    "gone": "{model} zu Hause ist nicht mehr eingerichtet." + _NICHT_GEFRAGT,
}


#: work in the background that waits for the model at home
WAITS = "{model} at home does not answer right now. This waits and runs as soon as it does."
WAITS_HELD = WAITS + " {other} on the internet could do it at once, but you have not allowed that."
#: work in the background that has a question while another one is open in its chat
WAITS_TO_ASK = "There is a question here too. It comes when the one that is open is settled."


class HeldBack(Exception):
    """The same, before anything was asked at all."""

    def __init__(self, model: str, other: str, why: str) -> None:
        super().__init__(HELD[why].format(model=model, other=other))
        self.code = HOME_ONLY
        self.extra = {"why": why, "model": model, "other": other}


def why(said: str) -> str:
    """What the gateway noted of a failure (``HTTP 400 …``, ``not reachable (…)``), as
    ``too_long``, ``refused`` (both stay until something changes) or ``away`` (that passes)."""
    status = int(m[1]) if (m := re.match(r"HTTP (\d{3})", said)) else 0
    if status == 413 or (status and window.too_long(said)):
        return "too_long"
    return "refused" if 400 <= status < 500 and status not in (408, 425, 429) else "away"


def passes(exc: BaseException) -> bool:
    """Whether the failure is one of the moment (nobody there, busy, out of order), so that the
    same work can be done later. What the model refuses it refuses tomorrow as well."""
    if type(exc).__name__ == "PartialStreamError" and exc.__cause__ is not None:
        exc = exc.__cause__
    code = describe_failure(exc)[0]
    if code == HOME_ONLY:
        return _relay_error(exc).get("why") == "away"
    if code not in ("network", "timeout", "busy", "provider"):
        return False
    status = getattr(exc, "status_code", None)
    return why(f"HTTP {status} {exc}" if status else "") == "away"


# The relay's own refusals (cloud/nanomuse_cloud/service.py, api.py) by their error code.
_RELAY: dict[str, tuple[str, str]] = {
    "allowance_exhausted": (
        "allowance",
        "The usage limit the operator of this server set for your account is reached. They can raise it, or you add your own model key under Connections; your sign-in and your devices keep working either way.",
    ),
    "daily_cap": (
        "allowance",
        "Today's share of this account's usage limit is used up; it comes back tomorrow. Your own model key under Connections keeps you going now.",
    ),
    "out_of_tokens": (
        "allowance",
        "This account's usage limit is reached. Add your own model key under Connections to keep going.",
    ),
    "rate_limited": ("busy", "Too many requests at once; wait a moment and try again."),
    "content_rejected": (
        "request",
        "The model provider's content check declined this request; try different words.",
    ),
    "upstream_busy": ("busy", "The model provider is busy; try again in a moment."),
    "upstream_auth": (
        "relay",
        "The relay's model provider refused its key; the operator has been told. Your own key under Connections works meanwhile.",
    ),
    "upstream_model": (
        "model",
        "The model provider does not know this model right now; pick another under Connections.",
    ),
    "upstream_unconfigured": (
        "relay",
        "Puck Server has no model key configured; the operator has been told.",
    ),
    "account_disabled": ("account", "This Puck Server account is disabled."),
    "bad_key": (
        "account",
        "The Puck Server sign-in is no longer valid; sign in again under Account.",
    ),
    "model_not_offered": (
        "model",
        "That model is not offered by Puck Server; pick another under Connections.",
    ),
    # 413: the request body passed the relay's cap or the model's window
    "too_large": (
        "too_long",
        "That message is too large for the model's window. Shorten it, leave out some attachments, or start a new chat.",
    ),
    "not_invited": (
        "account",
        "This server is private and that address is not on its list. Ask whoever runs it to add you.",
    ),
    "too_many_in_flight": (
        "busy",
        "Too many turns are running on this account at once; wait for one to finish and try again.",
    ),
    "provider_busy": ("busy", "The model provider is busy; try again in a moment."),
    # relay 0.22: the operator's switches (docs/cloud.md, Controls)
    "signup_closed": (
        "account",
        "New sign-ups are paused on this relay for now; existing accounts keep working. Try again later.",
    ),
    "service_paused": (
        "relay",
        "Puck Server is paused by its operator for now; your sign-in and your data are kept. Try again later.",
    ),
    "sync_paused": (
        "relay",
        "Conversation sync is paused on this relay for now; what is stored is kept and your devices keep working on their own.",
    ),
    "hub_paused": (
        "relay",
        "The device hub is paused on this relay for now; each device keeps working on its own.",
    ),
    # the showcase's gateway (demo/showcase/gateway, sessions.py): a demo Muse's share of the
    # model for one visit, and the showcase's for the day, not a provider's rate limit
    "session_budget": (
        "allowance",
        "This demo Muse has used its share of the model for this visit. Start over for a new one, or install Puck and use your own key.",
    ),
    "daily_budget": (
        "allowance",
        "The showcase has used today's share of the model; it comes back tomorrow. Install Puck and use your own key to keep going.",
    ),
}

# relay 0.22: ``allowance_exhausted`` with ``paused: true`` — its shared models switched off
# by the operator, no limit reached; the same shape, so the apps draw the same card, other words.
_ALLOWANCE_PAUSED = (
    "allowance",
    "The operator of this server has paused its models for now; your limit is not used up. Your own model key under Connections keeps you going; your sign-in and your devices stay as they are.",
)


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip() or type(exc).__name__
    return text.splitlines()[0][:200]


def _relay_error(exc: BaseException) -> dict[str, Any]:
    """The relay's error object (``{"code", "message", …}``) if the exception carries one."""
    body: Any = getattr(exc, "body", None)
    if isinstance(body, dict):
        inner = body["error"] if isinstance(body.get("error"), dict) else body
        return dict(inner)
    extra = getattr(exc, "extra", None)
    if isinstance(extra, dict):
        return {"code": getattr(exc, "code", None), **extra}
    return {}


def _relay_code(exc: BaseException) -> str | None:
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code:
        return code
    code = _relay_error(exc).get("code")
    return code if isinstance(code, str) and code else None


# What the relay says beside the words when the limit is reached: what is left and the
# own-key guide.
# The 0.5 co-creation fields ride along for the apps of the time (always false / 0 now).
_ALLOWANCE_FIELDS = (
    "left",
    "grant",
    "contribute_bonus_available",
    "contribute_bonus_cny",
    "own_key_docs",
    "paused",  # relay 0.22: the shared models switched off by the operator
)


def allowance_detail(exc: BaseException) -> dict[str, Any] | None:
    """The structured part of a ``429 allowance_exhausted`` refusal, or None."""
    if _relay_code(exc) != "allowance_exhausted":
        return None
    err = _relay_error(exc)
    return {k: err[k] for k in _ALLOWANCE_FIELDS if k in err}


def describe_failure(exc: BaseException) -> tuple[str, str]:
    """``(code, sentence)`` for a run that ended in ``exc``."""
    # Unwrap PartialStreamError so the UI classifies the underlying provider/network/timeout fault.
    if type(exc).__name__ == "PartialStreamError" and exc.__cause__ is not None:
        exc = exc.__cause__
    code = _relay_code(exc)
    if code == "allowance_exhausted" and _relay_error(exc).get("paused") is True:
        return _ALLOWANCE_PAUSED
    if code in _RELAY:
        return _RELAY[code]
    if code == HOME_ONLY and (why := _relay_error(exc).get("why")) in HELD:
        return HOME_ONLY, HELD[str(why)]
    if isinstance(code, str) and code.startswith("upstream"):
        return "provider", "The model provider is having trouble; try again in a moment."
    if type(exc).__name__ == "GeminiOAuthError":
        status = getattr(exc, "status", None)
        if status in (401, 403):
            return (
                "key",
                "Gemini OAuth authorization expired or was refused. Sign in again under Connections.",
            )
        if status == 429:
            return "busy", "Gemini is rate-limiting this account; wait a moment and try again."
        if isinstance(status, int) and status >= 500:
            return "provider", "Gemini is having trouble; try again in a moment."
        return "request", f"Gemini refused the request: {_first_line(exc)}"
    if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
        return "key", "The model provider refused the API key. Check it under Connections."
    if isinstance(exc, openai.NotFoundError):
        return "model", "The endpoint does not know this model. Pick another under Connections."
    if isinstance(exc, openai.RateLimitError):
        return "busy", "The model provider is rate-limiting this key; wait a moment and try again."
    if isinstance(
        exc, openai.APITimeoutError | asyncio.TimeoutError | TimeoutError | httpx.TimeoutException
    ):
        return "timeout", "The model took too long to answer. Try again."
    if isinstance(exc, openai.APIConnectionError | httpx.TransportError | ConnectionError):
        return "network", "Could not reach the model provider. Check the connection and try again."
    if isinstance(exc, openai.BadRequestError):
        if window.too_long(window.told(exc)):
            return (
                "too_long",
                "This is too long for this model. Start a new chat, or pick a model with a larger context.",
            )
        return "request", f"The model refused the request: {_first_line(exc)}"
    if isinstance(exc, openai.InternalServerError):
        return "provider", "The model provider is having trouble; try again in a moment."
    if isinstance(exc, openai.APIError):
        return "provider", f"The model provider answered with an error: {_first_line(exc)}"
    return "unknown", f"Something went wrong: {type(exc).__name__}: {_first_line(exc)}"


#: what the ChatGPT sign-in calls it (:class:`nanomuse.llm.chatgpt.ChatGPTError`)
_SIGN_IN = {
    "quota": "allowance",
    "unreachable": "network",
    "not_signed_in": "key",
    "region_blocked": "key",
}


def reason_of(exc: BaseException) -> str:
    """The code alone, for a count. A sign-in's client tells its error as the cause of a plain one."""
    code = describe_failure(exc)[0]
    while code == "unknown" and (cause := exc.__cause__) is not None:
        exc = cause
        status = getattr(exc, "status", None)
        code = describe_failure(exc)[0]
        if code == "unknown":
            code = _SIGN_IN.get(str(getattr(exc, "code", "")), code)
        if code == "unknown" and isinstance(status, int):
            code = {401: "key", 403: "key", 404: "model", 408: "timeout", 429: "busy"}.get(
                status, "provider" if status >= 500 else "request"
            )
    return code


def spelled_out(notice: dict[str, Any]) -> str:
    """The sentence of a notice with its names in it, for whoever does not fill them in."""
    text = str(notice.get("text") or "")
    for name, value in (notice.get("vars") or {}).items():
        text = text.replace("{" + name + "}", str(value))
    return text


def failure_notice(exc: BaseException, thread_id: str) -> dict[str, Any]:
    """The ``notice`` event for the apps: the sentence, the code, and the raw detail for
    bug reports (collapsed in the apps, never the only thing shown)."""
    code, text = describe_failure(exc)
    notice: dict[str, Any] = {
        "type": "notice",
        "level": "error",
        "code": code,
        "text": text,
        "detail": f"{type(exc).__name__}: {str(exc).strip()[:400]}",
        "thread": thread_id,
    }
    if code == HOME_ONLY:
        held = _relay_error(exc)
        notice["vars"] = {k: str(held.get(k) or "") for k in ("model", "other")}
        notice["detail"] = str(held.get("detail") or "")
        if not notice["detail"]:
            del notice["detail"]
    allowance = allowance_detail(exc)
    if allowance is not None:
        # the apps draw the ways on (own key, a plan) from this
        notice["allowance"] = allowance
    return notice
