"""What Puck says when a service does not renew an access.

Many services give out an access for a few hours (GitHub: eight) and a second key to renew it
with. The OAuth library does that by itself before a call. When the service refuses, only a new
sign-in helps, and somebody has to be told so in words.
"""

from __future__ import annotations

from typing import Any

LATER = (
    "'{server}' does not renew Puck's access right now, so nothing was done there. The sign-in is "
    "kept. Try again in a few minutes."
)
ENDED = (
    "The sign-in at '{server}' has ended, so nothing was done there. Tell the person to open "
    "Connections, then Connectors, and to connect '{server}' again. Do not try it again before."
)
MORE = (
    "The sign-in at '{server}' does not allow this, so nothing was done there. The person can "
    "connect '{server}' again under Connections, then Connectors, and allow more."
)

#: a vendor that no longer knows the app: signing in again shows what is wrong with it
_APP_REFUSED = ("invalid_client", "unauthorized_client", "incorrect_client_credentials")


def why(exc: BaseException | None) -> str:
    """``ended``, ``more`` (an access that was not given), ``later``, or "" for anything else."""
    try:
        from mcp.client.oauth import (
            AuthorizationRequiredError,
            OAuthError,
            OAuthUnavailableError,
        )
    except ImportError:
        return ""
    while isinstance(exc, BaseExceptionGroup):
        found = next((e for e in exc.exceptions if why(e)), None)
        if found is None:
            return ""
        exc = found
    if isinstance(exc, OAuthUnavailableError):
        return "later"
    if isinstance(exc, AuthorizationRequiredError):
        return "more" if exc.reason == "insufficient_scope" else "ended"
    if isinstance(exc, OAuthError) and exc.error_code in _APP_REFUSED:
        return "ended"
    return ""


def sentence(reason: str, server: str) -> str:
    return {"later": LATER, "ended": ENDED, "more": MORE}[reason].format(server=server)


def is_over(status: Any) -> bool:
    """Whether the stored sign-in (``AuthStatus``) needs the person."""
    code = getattr(status.failure, "error_code", None)
    return status.state == "expired" or code in _APP_REFUSED


__all__ = ["is_over", "sentence", "why"]
