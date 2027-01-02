"""HTTP + WebSocket API for the Puck app (and anything else that wants to talk to your Puck).

    GET  /api/state                      snapshot: profile, status, threads, goals, settings
    GET  /api/threads                    list threads          POST /api/threads {title}
    GET  /api/threads/{id}/events        timeline (?limit&before&since)
    GET  /api/search                     the chats with these words (?q)
    POST /api/threads/{id}/send {text}   queue a message (non-blocking); {voice, files} a voice message
    POST /api/threads/{id}/voice/{event}/again   DELETE /api/threads/{id}/voice/{event}   its recording
    POST /api/voice/speak {text, part}   one piece of a text as a WAV file
    POST /api/approvals/{id} {approved, scope, reason}
    DELETE /api/approvals                 forget every granted permission
    DELETE /api/approvals/grants/{key}    revoke one (key = "tool" or "tool:target")
    GET  /api/goals  POST /api/goals  GET|PATCH|DELETE /api/goals/{id}  POST /api/goals/{id}/advance|steps|check-in
    POST /api/goals/{id}/proposal/accept  DELETE /api/goals/{id}/proposal   the agent's plan change
    GET  /api/memory  POST /api/memory  DELETE /api/memory/{id}
    POST /api/memory/tidy (?dry_run=1)   GET /api/memory/changes   POST /api/memory/changes/{id}/restore
    GET  /api/ideas (?refresh=1)
    GET  /api/rooms                      tasks, ideas, triggers and saved posts, the same on every device
    POST /api/rooms {op, ...}            one change to them (docs/cloud.md)
    GET  /api/library (?limit)           the files with their favourites and the chat they come from
    GET  /api/activity                   audit tail + approvals granted
    GET  /api/feed                        what happened without you asking
    GET  /api/feed/posts                  posts written for you, and your feed instructions
    PUT  /api/feed/posts/{id}/liked       {liked}: a like, or none, on every device
    PUT  /api/feed/instructions           what you want to read there
    POST /api/feed/posts/refresh          write a new batch now
    GET  /api/upcoming                    next background pass and the goals in line
    POST /api/tick                        run the scheduler's pass now (the phone's alarm)
    GET  /api/calendar (?days&refresh=1)  today's and tomorrow's events from the calendar feeds
    GET  /api/spaces  GET /api/files  GET /api/files/{path}  POST /api/files/upload?name=  (body: the bytes)
    GET|PUT /api/settings
    GET  /api/connections                 model, email, browser, MCP servers, vault names
    POST /api/connections/email/mailboxes  DELETE …/{name}   more mailboxes than the first
    PUT  /api/connections/llm|embeddings|email|browser|calendar   POST /api/connections/llm|embeddings|email|calendar/test
    PUT  /api/connections/gui             the hands' model (a protocol or a catalogue id, as for llm)   POST /api/connections/gui/test
    GET|PUT /api/connections/image|video  where pictures and clips come from: provider (a catalogue id), model, base_url, api_key
    POST /api/llm/models                 the models an endpoint offers (live /models, else the catalogue)
    POST /api/connections/endpoints {label,base_url,api_key,models}  PUT|DELETE /api/connections/endpoints/{id}
    POST /api/connections/endpoints/{id}/models   custom OpenAI-compatible endpoints, several at once (#294)
    GET  /api/providers (?lang=en|zh&region=cn|global)  the provider catalogue, which slots use which, what that covers
    POST /api/chatgpt/login  GET /api/chatgpt/status  GET /api/chatgpt/usage
    POST /api/chatgpt/callback {url}  POST /api/chatgpt/logout
    POST /api/connections/calendar/feeds {name,url}  DELETE /api/connections/calendar/feeds/{name}
    PUT  /api/connections/contacts {enabled}  POST /api/connections/contacts/sources {name,url}
    POST /api/connections/contacts/import?name= (body: the .vcf text)  DELETE /api/connections/contacts/sources/{name}
    POST /api/connections/contacts/test      GET /api/contacts?q=&limit=   look people up
    GET  /api/skills  GET /api/skills/{name}  PUT /api/skills/{name} {content}  DELETE /api/skills/{name}
    POST /api/skills/{name}/enabled {enabled}  POST /api/skills/import {url}
    POST /api/connections/mcp  DELETE /api/connections/mcp/{name}  PUT /api/connections/mcp/{name}/share {on}
    GET  /api/vault  PUT|DELETE /api/vault/{name}   (names only ever come back)
    POST /api/onboarded
    GET  /api/firstrun (?lang=en|zh|de)      the first conversation: phase, chips, the three opening lines
    POST /api/firstrun/start {lang}  POST /api/firstrun/pick {name}  POST /api/firstrun/dismiss
    GET  /api/nudges                      for a page from before build 26: never ask for a star
    GET|PUT /api/sync/state {enabled}     conversations synced between the account's devices: the switch, the cursor, the relay's counts
    POST /api/sync/delete                 delete what the relay stores for the account (the switch stays)
    POST /api/sync/pull                   pull the other devices' changes now
    GET  /api/update (?refresh=1)         installed and latest release (nanomuse.cn/dl first, GitHub second; a day's cache)
    GET  /api/avatar                      the avatar studio: can a face be drawn, the session under way
    POST /api/avatar/begin {description, style?}  a session: the card with the cost in the chat
    POST /api/avatar/start|choose|cancel {session, index?}   draw (or redraw) the four, pick one, stop
    POST /api/avatar/moods                the poses of the current face drawn again
    WS   /ws                              live events; the first frame is {"kind": "auth", "token": …}
    WS   /ws/notices                      notifications for a desktop window (notices.py); the same first frame

All endpoints require ``Authorization: Bearer <token>`` unless ``server.auth = false``.
The token is printed (with a QR code, in the link's ``#fragment``) by ``nanomuse serve``.
The bytes the app shows inline — ``/api/files/*`` and the browser frames — also open with
a link the client signed with its token (``?exp=&sig=``, :mod:`nanomuse.server.tickets`),
so no token travels in a URL. ``?token=`` is no longer accepted (0.1.33): a request that
still carries one gets a 401 with a message saying where the token goes now.
"""

from __future__ import annotations

import asyncio
import contextlib
import mimetypes
import os
import secrets
import sqlite3
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, Literal
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import Base64Bytes, BaseModel, Field, StrictBool, ValidationError

from nanomuse import apart
from nanomuse.avatar.studio import StudioError
from nanomuse.bridge.server import BridgeError
from nanomuse.cloud import CloudError
from nanomuse.coding.service import CodingError
from nanomuse.config import Settings
from nanomuse.confirm import ConfirmError, ConfirmNeeded
from nanomuse.connector_check import ConnectFailed
from nanomuse.connectors import SignInFailed
from nanomuse.fences import MAX_NAME
from nanomuse.hub.client import HubError
from nanomuse.hub.provider_sync import CHATGPT_SHARE_KEY
from nanomuse.llm.chatgpt import ChatGPTError
from nanomuse.llm.chatgpt_proxy import bearer_check, build_router
from nanomuse.llm.vision import file_mime
from nanomuse.logger import logger
from nanomuse.sandbox import in_container
from nanomuse.server import data_export, tickets
from nanomuse.server.call_link import CallRefused, note_refusal
from nanomuse.server.channels_api import install_channels
from nanomuse.server.events import MAIN_THREAD
from nanomuse.server.model_roles import build_router as build_model_router
from nanomuse.server.questions import Answered
from nanomuse.server.sent import SentConflict
from nanomuse.server.service import MuseService, goal_to_dict
from nanomuse.server.spaces import scan_spaces, valid_space_name
from nanomuse.server.update import UpdateCheck
from nanomuse.social.atproto import METADATA as BLUESKY_METADATA
from nanomuse.speech.client import SpeechError
from nanomuse.tresor import TresorError, sealed_message
from nanomuse.workspace import open_checked

if TYPE_CHECKING:
    from starlette.types import Scope

STATIC_DIR = Path(__file__).parent / "static"
ARTIFACT_CSP = (
    "sandbox; "
    "default-src 'none'; "
    "script-src 'none'; "
    "style-src 'unsafe-inline'; "
    "img-src data: blob:; "
    "font-src data:; "
    "media-src data: blob:; "
    "connect-src 'none'; "
    "object-src 'none'; "
    "frame-src 'none'; "
    "worker-src 'none'; "
    "form-action 'none'; "
    "base-uri 'none'"
)
# Said to a client that still puts the token in the URL (taken until 0.1.32).
SIGN_IN_COOKIE = "puck_connector"
LEGACY_TOKEN_MESSAGE = (
    "the token no longer travels in the URL: send it as 'Authorization: Bearer …' "
    "(or as the socket's first frame); update the app, or pair again with a #token= link"
)


# ----------------------------------------------------------------------------- request models
class OpenFileResponse(FileResponse):
    """An open file, sent by what was opened: whatever stands at its path by now, a link to
    another file included, does not matter. Linux only, like the separation that needs it."""

    def __init__(self, file: IO[bytes], **options: Any) -> None:
        super().__init__(f"/proc/self/fd/{file.fileno()}", **options)
        self._file = file

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._file.close()


class SendBody(BaseModel):
    text: str = Field("", max_length=20_000)
    # workspace paths from POST /api/files/upload; a message may be attachments alone
    files: list[str] = Field(default_factory=list, max_length=10)
    # the language of the client's screens (a BCP-47 tag such as "en" or "zh-CN"); the reply
    # is written in it unless Settings fixes one. Optional: without it the message's script decides.
    language: str = Field("", max_length=20)
    # "cloud": *Use nanoMuse Cloud this time*; this one turn runs on the account's recommended
    # chat model, the next is back on the configured model. 401 `signed_out` when signed out.
    via: str = Field("", max_length=20)
    # the id the page gave this message. The same id again answers with the first one's event
    # and runs nothing; without it (an older page, a script) every request is a new message.
    mid: str = Field("", max_length=64)
    # the one file is a recording the person made just now, so long: its words are the message
    voice: bool = False
    seconds: float = Field(0, ge=0, le=86_400)
    # what this answers: {"kind": "message" or "post", "id"} (nanomuse/replies.py)
    reply_to: dict[str, Any] | None = None
    # a tapped answer: {"id" of the question, "n" of the answer from 0} (server/questions.py)
    choice: dict[str, Any] | None = None


class SpeakBody(BaseModel):
    text: str = Field(..., min_length=1, max_length=20_000)
    part: int = Field(0, ge=0)
    language: str = Field("", max_length=20)
    # to try a voice before it is saved
    voice: str | None = Field(None, max_length=120)
    speed: float | None = Field(None, ge=0.25, le=4)


class CallBody(BaseModel):
    thread: str = MAIN_THREAD
    #: the device's offer, as WebRTC describes a connection
    sdp: str = Field(..., min_length=1, max_length=40_000)
    language: str = Field("", max_length=20)
    #: only the person hears it: headphones
    private: bool = False


class DuringCallBody(BaseModel):
    sdp: str = Field("", max_length=40_000)
    private: bool = False
    away: bool = False
    confirming: bool = False
    card: str = Field("", max_length=80)
    seen: str = Field("", max_length=80)


class ThreadBody(BaseModel):
    title: str = ""


class ImportFile(BaseModel):
    name: str = Field(max_length=300)
    data: Base64Bytes


class ImportBody(BaseModel):
    origin: str = Field(default="", max_length=60)
    text: str = ""
    files: list[ImportFile] = Field(default=[], max_length=200)


class ImportPick(BaseModel):
    ids: list[str]


class InterestLevelBody(BaseModel):
    level: int | None = Field(default=None, ge=1, le=5)


class InterestBody(InterestLevelBody):
    topic: str = Field(min_length=1, max_length=200)


class FeedbackBody(BaseModel):
    """A thumb on a reply (``event`` + ``vote`` ``up``/``down``/"" to take it back, and
    ``reason`` when the person said: ``wrong``, ``unhelpful``, ``unsafe``, ``slow``,
    ``other``), or why Stop was pressed (``stop_reason``: ``wrong``, ``slow``,
    ``changed_mind``, ``done``, ``other``, ``skipped``). Either, not both."""

    event: str = Field("", max_length=64)
    vote: str = Field("", max_length=8)
    reason: str = Field("", max_length=16)
    stop_reason: str = Field("", max_length=16)


class FeedInstructionsBody(BaseModel):
    """The feed's preferences; only the fields given change (``daily``/``time`` are the
    daily routine, see ``MuseService.feed_posts``)."""

    revision: str | None = None
    instructions: str | None = None
    followups: bool | None = None
    followup_push: bool | None = None
    chat_followups: bool | None = None
    on_change: bool | None = None
    daily: bool | None = None
    time: str | None = None
    # the look around for new finds (nanomuse/server/discovery.py)
    discover: bool | None = None


class FeedTold(BaseModel):
    title: str = Field(default="", max_length=300)
    url: str = Field(default="", max_length=4000)
    at: str = Field(default="", max_length=40)


class FeedToldBody(BaseModel):
    """Stories somebody else has reported: plain addresses, or a title and an address.
    ``feed`` takes over the posts that are in the Feed now as well."""

    items: list[str | FeedTold] = Field(default_factory=list, max_length=5000)
    feed: bool = False


class FeedLikeBody(BaseModel):
    liked: bool


class FeedRefreshBody(BaseModel):
    revision: str | None = None


class PublicWatchToggle(BaseModel):
    revision: str
    enabled: bool | None = None
    share_public_updates: bool | None = None


class PublicWatchAdd(BaseModel):
    revision: str
    kind: str = Field(max_length=32)
    target: str = Field(min_length=1, max_length=512)


class PublicWatchAction(BaseModel):
    revision: str
    action: str = Field(max_length=16)
    kind: str = Field("", max_length=32)
    target: str = Field("", max_length=512)


class SourceKeepBody(BaseModel):
    days: int


class SourceForgetBody(BaseModel):
    id: str


class SourceBody(BaseModel):
    id: str = Field(min_length=1, max_length=120)  # of a source, or "group:" and a group's
    reach: Literal["off", "on_request", "automatic", "group"]


class ContextWatchBody(BaseModel):
    revision: str
    resources: list[str] = Field(max_length=6)
    local_context: bool


class ApprovalBody(BaseModel):
    approved: StrictBool  # the word "true" is no yes
    scope: str = "once"
    reason: str = ""


class GoalBody(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    steps: list[str] = Field(default_factory=list)
    category: str = ""
    due: str = ""
    check_in: str = ""
    done_when: str = Field(default="", max_length=300)
    waiting_for: str = Field(default="", max_length=300)
    recheck: str = ""


class GoalPatch(BaseModel):
    status: str | None = None
    note: str | None = None
    step_index: int | None = None
    step_status: str | None = None
    step_note: str | None = None
    # the goal's own fields; "" clears all but the title
    title: str | None = Field(default=None, max_length=200)
    description: str | None = None
    category: str | None = None
    due: str | None = None
    check_in: str | None = None
    done_when: str | None = Field(default=None, max_length=300)
    waiting_for: str | None = Field(default=None, max_length=300)
    recheck: str | None = None


class StepBody(BaseModel):
    title: str = Field(min_length=1, max_length=300)


class ReminderBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    title: str = Field(default="", max_length=80)
    kind: str = "remind"
    at: str = ""
    repeat: str = ""
    thread: str = ""


class ReminderPatch(BaseModel):
    text: str | None = Field(default=None, max_length=2000)
    title: str | None = Field(default=None, max_length=80)  # "" goes back to one from the text
    at: str | None = None
    repeat: str | None = None
    paused: bool | None = None


class TriggerBody(BaseModel):
    kind: str = Field(pattern="^(mail|event|watch|hook|device)$")
    text: str = Field(default="", max_length=4000)  # may be empty for `watch`: the usual one
    language: str = Field(default="", max_length=40)
    match: str = Field(default="", max_length=200)
    lead_minutes: int = Field(default=30, ge=0, le=1440)
    thread: str = ""
    title: str = Field(default="", max_length=80)


class TriggerPatch(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=4000)
    match: str | None = Field(default=None, max_length=200)
    title: str | None = Field(default=None, max_length=80)  # "" goes back to one from the text
    lead_minutes: int | None = Field(default=None, ge=0, le=1440)
    paused: bool | None = None


class MemoryBody(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    category: str = "profile"


class SentinelReviewBody(BaseModel):
    """An optional observer. It cannot grant or deny permission to execute tools."""

    mode: Literal["off", "observe"] | None = None
    provider: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, max_length=2000)
    # Omitted / null keeps the saved key, and an empty string removes it.
    api_key: str | None = Field(default=None, max_length=4000)


class SettingsBody(BaseModel):
    profile: dict[str, Any] | None = None
    sentinel_mode: str | None = None
    notify_mail_text: bool | None = None
    voice_keep_days: int | None = None  # 0, 7, 30, 365 or -1 (always)
    sentinel_review: SentinelReviewBody | None = None
    show_thinking: bool | None = None
    language: str | None = None


class LLMBody(BaseModel):
    provider: str | None = None
    model: str | None = None
    base_url: str | None = None
    tool_mode: str | None = None
    # a new key goes straight into the vault; "" removes the key; None keeps it
    api_key: str | None = None
    # `[llm] proxy`: http(s):// or socks5(h):// for this slot's requests only; "" clears it
    proxy: str | None = None
    # one of the endpoint list (#294): the slot takes its address and its key; provider,
    # base_url and api_key in the body are then ignored
    endpoint: str | None = None


class MediaBody(BaseModel):
    """One of the ``image`` / ``video`` slots. ``provider`` is a catalogue id, or ``openai``
    / ``openai_responses`` with a ``base_url``; ``model`` empty means the catalogue's default;
    ``api_key`` goes into the vault, "" removes it, None keeps it. All four "" clears the
    slot: pictures (clips) come from the chat provider again, or the account. ``endpoint``
    names one of the endpoint list instead of a provider (#294)."""

    provider: str | None = None
    model: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    endpoint: str | None = None


class GuiBody(BaseModel):
    """The phone operator: its switch and its model. ``provider`` is a protocol or a
    catalogue id, as for the chat model; ``api_key`` goes into the vault, "" removes it,
    None keeps it; ``endpoint`` names one of the endpoint list instead (#294)."""

    enabled: bool | None = None
    provider: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, max_length=2000)
    api_key: str | None = Field(default=None, max_length=4000)
    endpoint: str | None = Field(default=None, max_length=200)


class HandsBody(BaseModel):
    """This computer's own screen and hands: the switch, which backend drives them and
    whether the operator sees the whole screen or one window. An unknown ``backend`` or
    ``mode`` is 400 with the choices (checked in :meth:`Connections.set_hands`)."""

    enabled: bool | None = None
    backend: str | None = Field(default=None, max_length=40)
    mode: str | None = Field(default=None, max_length=40)


class LLMModelsBody(BaseModel):
    preset: str = ""
    base_url: str = ""
    api_key: str = ""
    # one of the endpoint list (#294): its address and its own key
    endpoint: str = ""


class EndpointBody(BaseModel):
    """A custom OpenAI-compatible endpoint of the list (#294). ``base_url`` is required to
    add one; ``label`` empty means the host name; ``api_key`` goes into the vault, "" means
    no key (a local server), None keeps it; ``models`` are the ids the person typed, for an
    endpoint that does not list its own (a string with commas, or a list)."""

    label: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, max_length=2000)
    api_key: str | None = Field(default=None, max_length=4000)
    models: str | list[str] | None = None


class ModelRoleBody(BaseModel):
    role: str
    source: str = ""
    model: str = ""


class ChatGptCallbackBody(BaseModel):
    # the full address the browser landed on: http://localhost:1455/auth/callback?code=…&state=…
    url: str = Field(min_length=1, max_length=4000)


class EmbeddingsBody(BaseModel):
    mode: str | None = None  # auto | on | off
    model: str | None = None  # "" → the default for the endpoint
    base_url: str | None = None  # "" → the model's endpoint
    api_key: str | None = None  # into the vault; "" → the model's key; None keeps it


class SearchBody(BaseModel):
    # duckduckgo | brave | tavily | serply | you | parallel | keenable | specstream | aimlapi
    # | searchapi | webrouter | searxng
    provider: str | None = None
    api_key: str | None = None  # into the vault; "" removes it; None keeps it
    base_url: str | None = None  # SearXNG instance


class ConnectReviewChoice(BaseModel):
    revision: str
    enabled: bool


class EmailBody(BaseModel):
    enabled: bool | None = None
    address: str | None = None
    password: str | None = None
    imap_host: str | None = None
    imap_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_host: str | None = None
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_starttls: bool | None = None


class MailboxBody(BaseModel):
    """A mailbox besides the first one; the same name again changes it."""

    name: str = Field(min_length=1, max_length=60, pattern=r"^[^/\x00-\x1f]+$")
    address: str
    password: str | None = None
    imap_host: str
    imap_port: int = Field(default=993, ge=1, le=65535)
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_starttls: bool = True


class BrowserBody(BaseModel):
    enabled: bool
    # help with captchas for people who do not see them; left as it is when absent
    captcha_help: bool | None = None


class CalendarFeedBody(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    url: str = Field(min_length=1, max_length=2000)
    # with these, ``url`` is a calendar account's server
    user: str = Field(default="", max_length=200)
    password: str = Field(default="", max_length=500)


class ContactsSourceBody(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    url: str = Field(min_length=1, max_length=2000)


class ContactsBody(BaseModel):
    enabled: bool | None = None


class SkillBody(BaseModel):
    content: str = Field(max_length=70_000)  # the SKILL.md text


class SkillEnabledBody(BaseModel):
    enabled: bool


class SkillImportBody(BaseModel):
    url: str = Field(max_length=2000)


class CalendarBody(BaseModel):
    enabled: bool | None = None
    refresh_minutes: int | None = Field(default=None, ge=5, le=1440)
    day_start: str | None = None
    day_end: str | None = None


class MCPBody(BaseModel):
    review: ConnectReviewChoice | None = None
    name: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9_.-]+$")
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict, repr=False)
    risk: str = "moderate"
    egress: bool = True
    reads_private_data: bool = False
    # its tools only return public content: links from it may be opened, the Feed looks there
    public_source: bool = False
    # its tools are there only when a person asks in the chat; what they return stays there
    only_when_asked: bool = False
    # on the account's other devices too; left out: as the person shares model providers
    share: bool | None = None


class ShareBody(BaseModel):
    on: bool


class ConnectorBody(BaseModel):
    """What one entry of the catalogue asks for; which fields matter depends on the entry."""

    address: str = Field(default="", max_length=500)
    key: str = Field(default="", max_length=10_000, repr=False)
    client_id: str = Field(default="", max_length=500)
    client_secret: str = Field(default="", max_length=2_000, repr=False)
    # how far a sign-in may go; left out, it reads only
    access: Literal["", "read", "write"] = ""
    # begun in a window that opens the vendor's page in the browser: the return there gets a code
    window: bool = False


class SignInCodeBody(BaseModel):
    code: str = Field(min_length=1, max_length=40, repr=False)


class SecretBody(BaseModel):
    value: str = Field(min_length=1, max_length=10_000)


class OnboardedBody(BaseModel):
    done: bool = True


class FirstRunStartBody(BaseModel):
    # the language the opening is shown in ("en", "zh" or "de"); the agent's reply language when empty
    lang: str = Field("", max_length=10)


class FirstRunPickBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class BrowserControlBody(BaseModel):
    """The user drives the agent's browser. ``x``/``y`` are fractions of the frame."""

    action: str
    x: float | None = Field(default=None, ge=0, le=1)
    y: float | None = Field(default=None, ge=0, le=1)
    text: str | None = Field(default=None, max_length=4000)
    key: str | None = Field(default=None, max_length=40)
    dy: float | None = Field(default=None, ge=-5000, le=5000)
    url: str | None = Field(default=None, max_length=2000)


class BrowserPageBody(BaseModel):
    """What the person did with a control of the page (docs/browser.md). ``text`` may be a
    password: it goes to the page and is not kept, logged or answered."""

    action: str = Field(pattern="^(fill|click|select|key|back|reload|navigate)$")
    ref: str = Field(default="", max_length=60)
    text: str = Field(default="", max_length=4000, repr=False)
    values: list[int] = Field(default_factory=list, max_length=500)
    key: str = Field(default="", max_length=20)
    enter: bool = False
    url: str = Field(default="", max_length=2000)


class CaptchaListenBody(BaseModel):
    another: bool = False


class CaptchaAnswerBody(BaseModel):
    """What the person heard. It goes into the captcha's field and nowhere else."""

    text: str = Field(min_length=1, max_length=200, repr=False)


class HoldBody(BaseModel):
    """The user takes the browser, the computer or the phone over for a chat (contract C1)."""

    thread: str = Field(default=MAIN_THREAD, max_length=64)
    tool: str = Field(pattern="^(browser|computer|phone)$")
    reason: str | None = Field(default=None, max_length=300)


class PushSubscribeBody(BaseModel):
    # the PushSubscription.toJSON() of the browser: {endpoint, expirationTime, keys{p256dh, auth}}
    subscription: dict[str, Any]


class PushUnsubscribeBody(BaseModel):
    endpoint: str


class CloudCodeBody(BaseModel):
    identifier: str = Field(min_length=3, max_length=200)


class CloudVerifyBody(BaseModel):
    identifier: str = Field(default="", max_length=200)
    code: str = Field(min_length=4, max_length=12)


class CloudModelBody(BaseModel):
    model: str = Field(default="", max_length=120)


class AvatarBeginBody(BaseModel):
    description: str = Field(min_length=1, max_length=200)
    # the chat the card goes to; "" from the studio screen, which has no card
    thread: str = MAIN_THREAD
    # one of the studio's STYLES (the phone's list); Muse's 3D toy look when left out
    style: str = Field(default="muse", max_length=20)


class AvatarSessionBody(BaseModel):
    session: str
    index: int | None = None


class CloudModelsBody(BaseModel):
    """``POST /api/cloud/models``: the account's models as a source, on or off."""

    on: bool = True


class SyncStateBody(BaseModel):
    enabled: bool | None = None
    # C9: include side chats on this device by default
    side_chats: bool | None = None
    # mirror this device's Feed to the account's other devices and show theirs
    feed: bool | None = None


class CloudLoginBody(BaseModel):
    identifier: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=128)


class CloudPasswordBody(BaseModel):
    password: str = Field(default="", max_length=128)
    current: str | None = Field(default=None, max_length=128)


class CloudSignOutAllBody(BaseModel):
    all: bool = False


class ComputerKeyBody(BaseModel):
    name: str = Field(default="", max_length=200)


class CodingSendBody(BaseModel):
    agent: str = Field(min_length=1, max_length=20)
    text: str = Field(min_length=1, max_length=20000)
    session_id: str = Field(default="", max_length=120)
    workspace: str = Field(default="", max_length=1000)
    device: str = Field(default="", max_length=120)


class CodingStopBody(BaseModel):
    run: str = Field(min_length=1, max_length=40)
    device: str = Field(default="", max_length=120)


class HubBody(BaseModel):
    enabled: bool | None = None
    remote_control: bool | None = None
    name: str | None = Field(default=None, max_length=60)


class AskDeviceBody(BaseModel):
    device: str = Field(min_length=1, max_length=120)
    text: str = Field(default="", max_length=20_000)


# ----------------------------------------------------------------------------- app factory
def create_app(settings: Settings, service: MuseService | None = None) -> FastAPI:
    svc = service or MuseService(settings)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # The services get a few seconds to come up before the socket opens; past that the
        # app answers (and /api/health names the step still running) rather than leaving
        # a desktop shell staring at a closed port while an MCP server or a relay behind a
        # broken proxy takes its time.
        starting = asyncio.create_task(svc.start(), name="services-start")
        await asyncio.wait({starting}, timeout=settings.server.start_grace)
        on_ready = getattr(app.state, "on_ready", None)
        if callable(on_ready):
            on_ready()
        try:
            yield
        finally:
            if not starting.done():
                starting.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await starting
            await svc.stop()

    app = FastAPI(
        title="Puck",
        version=svc.settings_view()["version"],
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    app.state.service = svc

    if settings.server.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.server.cors_origins,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["X-Nanomuse-Code"],
        )

    # ------------------------------------------------------------------ auth
    def _check_token(token: str | None) -> None:
        if not svc.token:
            return
        if not token or not secrets.compare_digest(token.encode(), svc.token.encode()):
            raise HTTPException(status_code=401, detail="invalid or missing token")

    def auth(request: Request) -> None:
        header = request.headers.get("authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else None
        if token is None and "token" in request.query_params:
            # ``?token=`` lands in access logs; it was taken until 0.1.32 and is refused now.
            raise HTTPException(status_code=401, detail=LEGACY_TOKEN_MESSAGE)
        _check_token(token)

    def auth_or_signed(request: Request) -> None:
        """A header as everywhere — or, for the bytes an ``<img>``/``<video>``/``<iframe>``
        fetches, a link the client signed with its token (:mod:`nanomuse.server.tickets`)."""
        query = request.query_params
        if svc.token and "sig" in query and "authorization" not in request.headers:
            if tickets.check(svc.token, request.scope["path"], query.get("exp"), query.get("sig")):
                return
            raise HTTPException(status_code=401, detail="this link has expired")
        auth(request)

    dep = [Depends(auth)]
    dep_or_signed = [Depends(auth_or_signed)]

    def _thread_or_404(thread_id: str):  # noqa: ANN202
        thread = svc.threads.get(thread_id)
        if thread is None:
            raise HTTPException(404, "no such thread")
        return thread

    def _goal_or_404(goal_id: str):  # noqa: ANN202
        goal = svc.app.goals.get(goal_id)
        if goal is None:
            raise HTTPException(404, "no such goal")
        return goal

    # ------------------------------------------------------------------ state
    @app.get("/api/state", dependencies=dep)
    async def get_state() -> dict[str, Any]:
        return svc.state()

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        out = {"ok": True, "version": svc.settings_view()["version"], "auth": bool(svc.token)}
        if svc.starting:
            out["starting"] = svc.starting
        return out

    update_check = UpdateCheck(svc.settings.server.update_check)

    @app.get("/api/update", dependencies=dep)
    async def update_status(refresh: bool = False) -> dict[str, Any]:
        """The installed and the latest release (nanomuse.cn/dl first, GitHub second; a day's
        cache, ``?refresh=1`` asks now; see ``server.update_check``), and whether this server
        runs in a container, which decides how it is updated."""
        return {**await update_check.view(force=refresh), "container": in_container()}

    # ------------------------------------------------------------------ threads & chat
    @app.get("/api/threads", dependencies=dep)
    async def list_threads() -> list[dict[str, Any]]:
        """The current account's conversations and the ones no account has (contract C10);
        every local one when signed out."""
        return [t.meta() for t in svc.visible_threads()]

    @app.post("/api/threads", dependencies=dep)
    async def create_thread(body: ThreadBody) -> dict[str, Any]:
        return svc.create_thread(body.title).meta()

    @app.patch("/api/threads/{thread_id}", dependencies=dep)
    async def rename_thread(thread_id: str, body: ThreadBody) -> dict[str, Any]:
        thread = svc.rename_thread(thread_id, body.title)
        if thread is None:
            raise HTTPException(404, "no such thread")
        return thread.meta()

    @app.delete("/api/threads/{thread_id}", dependencies=dep)
    async def delete_thread(thread_id: str) -> dict[str, Any]:
        if thread_id == MAIN_THREAD:
            raise HTTPException(400, "the main chat cannot be deleted")
        if not svc.delete_thread(thread_id):
            raise HTTPException(404, "no such thread")
        return {"ok": True}

    @app.post("/api/threads/{thread_id}/stop", dependencies=dep)
    async def stop_thread(thread_id: str) -> dict[str, Any]:
        _thread_or_404(thread_id)
        return {"ok": svc.stop_thread(thread_id)}

    @app.post("/api/threads/{thread_id}/feedback", dependencies=dep)
    async def thread_feedback(thread_id: str, body: FeedbackBody) -> dict[str, Any]:
        """The lightest feedback: a thumb up or down beside a reply, or the reason for a
        Stop. Kept with the conversation; told to the account's record when signed in."""
        _thread_or_404(thread_id)
        try:
            if body.stop_reason:
                svc.stop_reason(thread_id, body.stop_reason)
                return {"ok": True}
            if not body.event:
                raise HTTPException(400, "event or stop_reason")
            ev = svc.feedback(thread_id, body.event, body.vote, body.reason)
            return {"ok": True, "event": ev}
        except KeyError:
            raise HTTPException(404, "no such event") from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/threads/{thread_id}/clear", dependencies=dep)
    async def clear_thread(thread_id: str) -> dict[str, Any]:
        _thread_or_404(thread_id)
        if not svc.clear_thread(thread_id):
            raise HTTPException(409, "thread is busy")
        return {"ok": True}

    @app.get("/api/search", dependencies=dep)
    async def search_chats(q: str = Query("", max_length=200)) -> dict[str, Any]:
        """The chats in which all these words were said."""
        return await svc.chat_search.chats(q)

    @app.get("/api/threads/{thread_id}/events", dependencies=dep)
    async def thread_events(
        thread_id: str,
        limit: int = Query(200, ge=1, le=1000),
        before: str | None = None,
        since: str | None = None,
    ) -> dict[str, Any]:
        """``since``: an event that has to be among them, however far back it is."""
        thread = _thread_or_404(thread_id)
        if since and (found := thread.timeline.get(since)) is not None:
            limit = max(limit, len(thread.timeline.events) - thread.timeline.events.index(found))
        events = thread.timeline.tail(limit, before)
        return {
            "thread": thread.meta(),
            "events": events,
            "has_more": bool(events)
            and bool(thread.timeline.events)
            and events[0].get("id") != thread.timeline.events[0].get("id"),
        }

    @app.post("/api/threads/{thread_id}/send", dependencies=dep)
    async def send_message(thread_id: str, body: SendBody) -> dict[str, Any]:
        if body.mid:
            try:
                known = svc.sent(body.mid)
                if known["state"] == "unknown":
                    _thread_or_404(thread_id)
                sent = svc.send_once(
                    body.mid,
                    thread_id,
                    body.text,
                    body.files,
                    body.language,
                    body.via,
                    body.voice,
                    body.seconds,
                    body.reply_to,
                    body.choice,
                )
            except (SentConflict, Answered) as exc:
                raise HTTPException(409, str(exc)) from exc
            except (ValueError, PermissionError) as exc:
                raise HTTPException(400, str(exc)) from exc
            except CloudError as exc:
                raise _cloud_http(exc) from exc
            except (sqlite3.Error, OSError) as exc:
                raise HTTPException(503, "Could not save the message") from exc
            chat = svc.threads.get(sent["thread"])
            return {**sent, "thread": chat.meta() if chat else None}
        thread = _thread_or_404(thread_id)
        try:
            event = svc.send(
                thread.id,
                body.text,
                files=body.files,
                language=body.language,
                via=body.via,
                voice=body.voice,
                seconds=body.seconds,
                reply_to=body.reply_to,
                choice=body.choice,
            )
        except Answered as exc:
            raise HTTPException(409, str(exc)) from exc
        except (ValueError, PermissionError) as exc:
            raise HTTPException(400, str(exc)) from exc
        except CloudError as exc:
            raise _cloud_http(exc) from exc
        return {"event": event, "thread": thread.meta()}

    @app.post("/api/threads/{thread_id}/voice/{event_id}/again", dependencies=dep)
    async def hear_again(thread_id: str, event_id: str) -> dict[str, Any]:
        """The words of a voice message once more, after it was not understood."""
        try:
            return {"event": svc.voice.again(thread_id, event_id)}
        except KeyError as exc:
            raise HTTPException(404, "the recording is not here any more") from exc

    @app.delete("/api/threads/{thread_id}/voice/{event_id}", dependencies=dep)
    async def delete_recording(thread_id: str, event_id: str) -> dict[str, Any]:
        """The recording goes, on every device; its words stay."""
        try:
            svc.voice.forget_by_id(thread_id, event_id)
        except KeyError as exc:
            raise HTTPException(404, "the recording is not here any more") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"ok": True}

    # ------------------------------------------------------------------ calls
    @app.get("/api/calls", dependencies=dep)
    async def calls_possible() -> dict[str, Any]:
        """Whether a call can be made, and what is missing when not."""
        missing = await svc.call_link.missing()
        return {"on": not missing, "missing": missing}

    @app.post("/api/calls", dependencies=dep)
    async def begin_call(body: CallBody, request: Request) -> dict[str, Any]:
        """A device calls: its offer, and the answer. What happens is on the socket (``call``)."""
        try:
            return await svc.call_link.begin(
                body.thread, body.sdp, body.language, body.private, request.url.hostname or ""
            )
        except KeyError as exc:
            note_refusal("begin", exc)
            raise HTTPException(404, "no such chat") from exc
        except ValueError as exc:
            note_refusal("begin", exc)
            raise HTTPException(409, str(exc)) from exc
        except CallRefused as exc:
            note_refusal("begin", exc)
            raise HTTPException(503, {"code": exc.code}) from exc

    @app.post("/api/calls/{call_id}/{what}", dependencies=dep)
    async def during_call(
        call_id: str, what: str, body: DuringCallBody, request: Request
    ) -> dict[str, Any]:
        """``offer`` after a lost connection, ``output`` (headphones or not, whether the page shows
        what confirms a step), ``yes`` to the
        question ``card``, ``hang-up``."""
        link = svc.call_link
        try:
            if what == "offer":
                return {"sdp": await link.again(call_id, body.sdp, request.url.hostname or "")}
            call = link.call(call_id)
        except KeyError as exc:
            raise HTTPException(404, "the call is over") from exc
        except CallRefused as exc:
            note_refusal("again", exc)
            raise HTTPException(503, {"code": exc.code}) from exc
        if what == "output":
            call.output(body.private, body.away, body.confirming)
        elif what == "yes":
            try:
                taken = call.yes(body.card, body.seen)
            except ConfirmNeeded as exc:
                raise HTTPException(403, {"code": exc.code, "message": str(exc)}) from exc
            if not taken:
                raise HTTPException(409, "this question is not open for a yes here")
        elif what == "hang-up":
            call.hang_up()
        else:
            raise HTTPException(404, "unknown")
        return {"ok": True}

    @app.post("/api/voice/speak", dependencies=dep)
    async def speak(body: SpeakBody) -> Response:
        """One piece of a text as a WAV file. ``X-Parts`` says how many there are."""
        try:
            sound, parts = await svc.voice.speak(
                body.text, body.part, body.language, body.voice, body.speed
            )
        except SpeechError as exc:
            code = 409 if exc.code in ("none", "key") else 502
            raise HTTPException(code, {"code": exc.code, "message": exc.detail}) from exc
        headers = {"X-Parts": str(parts), "Cache-Control": "no-store"}
        return Response(sound, media_type="audio/wav", headers=headers)

    @app.get("/api/messages/{mid}", dependencies=dep)
    async def message_state(mid: str) -> dict[str, Any]:
        """What became of a message the page sent under ``mid``; asked before it sends again."""
        try:
            return svc.sent(mid)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except (sqlite3.Error, OSError) as exc:
            raise HTTPException(503, "Could not read the message") from exc

    # ------------------------------------------------------------------ approvals
    @app.post("/api/approvals/{approval_id}", dependencies=dep)
    async def decide_approval(approval_id: str, body: ApprovalBody) -> Any:
        try:
            return await _decide_approval(approval_id, body)
        except ConfirmNeeded as exc:
            return JSONResponse({"detail": str(exc), "code": exc.code}, 403)

    async def _decide_approval(approval_id: str, body: ApprovalBody) -> dict[str, Any]:
        if approval_id in svc.hub.remote_approvals:
            # a card raised by another device's run, shown in its side chat here
            if not await svc.hub.decide_remote(approval_id, body.approved, reason=body.reason):
                raise HTTPException(502, "the device did not take the answer")
            return {"ok": True}
        if not svc.decide(approval_id, body.approved, body.reason, user_entered=True, on="web"):
            raise HTTPException(404, "no pending approval with that id")
        return {"ok": True}

    @app.delete("/api/approvals", dependencies=dep)
    async def reset_approvals() -> dict[str, Any]:
        svc.forget_approvals()
        return {"ok": True}

    @app.delete("/api/approvals/grants/{key:path}", dependencies=dep)
    async def revoke_grant(key: str) -> dict[str, Any]:
        if not svc.revoke_grant(key):
            raise HTTPException(404, "no such permission")
        return {"ok": True}

    # ------------------------------------------------------------------ goals
    @app.get("/api/goals", dependencies=dep)
    async def list_goals(
        status: str | None = None, category: str | None = None
    ) -> list[dict[str, Any]]:
        return [goal_to_dict(g) for g in svc.app.goals.list(status, category)]

    @app.post("/api/goals", dependencies=dep)
    async def create_goal(body: GoalBody) -> dict[str, Any]:
        try:
            goal = svc.app.goals.create(
                body.title,
                body.description,
                [s for s in body.steps if s.strip()],
                category=body.category,
                due=body.due,
                check_in=body.check_in,
                done_when=body.done_when,
                waiting_for=body.waiting_for,
                recheck=body.recheck,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        svc.vouch(goal.render())
        svc.bus.publish({"kind": "goals"})
        return goal_to_dict(goal)

    @app.get("/api/goals/{goal_id}", dependencies=dep)
    async def get_goal(goal_id: str) -> dict[str, Any]:
        return goal_to_dict(_goal_or_404(goal_id))

    @app.patch("/api/goals/{goal_id}", dependencies=dep)
    async def patch_goal(goal_id: str, body: GoalPatch) -> dict[str, Any]:
        before = _goal_or_404(goal_id).render()
        store = svc.app.goals
        try:
            if body.status:
                store.set_status(goal_id, body.status)
            if body.note:
                store.append_note(goal_id, body.note)
            if body.step_index is not None and (body.step_status or body.step_note is not None):
                store.update_step(goal_id, body.step_index, body.step_status, body.step_note)
            store.update(
                goal_id,
                title=body.title,
                description=body.description,
                category=body.category,
                due=body.due,
                check_in=body.check_in,
                done_when=body.done_when,
                waiting_for=body.waiting_for,
                recheck=body.recheck,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        svc.vouch(_goal_or_404(goal_id).render(), before)
        svc.bus.publish({"kind": "goals"})
        return goal_to_dict(_goal_or_404(goal_id))

    @app.post("/api/goals/{goal_id}/check-in", dependencies=dep)
    async def check_in_goal(goal_id: str) -> dict[str, Any]:
        """Send this goal's reminder now."""
        try:
            goal = svc.check_in(goal_id)
        except KeyError as exc:
            raise HTTPException(404, "no such goal") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return goal_to_dict(goal)

    @app.post("/api/goals/{goal_id}/proposal/accept", dependencies=dep)
    async def accept_proposal(goal_id: str) -> dict[str, Any]:
        goal = _goal_or_404(goal_id)
        if not goal.proposal:
            raise HTTPException(409, "nothing proposed")
        svc.app.goals.accept_proposal(goal_id)
        svc.bus.publish({"kind": "goals"})
        return goal_to_dict(_goal_or_404(goal_id))

    @app.delete("/api/goals/{goal_id}/proposal", dependencies=dep)
    async def dismiss_proposal(goal_id: str) -> dict[str, Any]:
        goal = _goal_or_404(goal_id)
        if not goal.proposal:
            raise HTTPException(409, "nothing proposed")
        svc.app.goals.dismiss_proposal(goal_id)
        svc.bus.publish({"kind": "goals"})
        return goal_to_dict(_goal_or_404(goal_id))

    @app.post("/api/goals/{goal_id}/steps", dependencies=dep)
    async def add_step(goal_id: str, body: StepBody) -> dict[str, Any]:
        _goal_or_404(goal_id)
        svc.app.goals.add_step(goal_id, body.title)
        svc.vouch(body.title)
        svc.bus.publish({"kind": "goals"})
        return goal_to_dict(_goal_or_404(goal_id))

    @app.post("/api/goals/{goal_id}/advance", dependencies=dep)
    async def advance_goal(goal_id: str) -> dict[str, Any]:
        try:
            goal = svc.advance_goal(goal_id)
        except KeyError as exc:
            raise HTTPException(404, "no such goal") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return goal_to_dict(goal)

    @app.delete("/api/goals/{goal_id}", dependencies=dep)
    async def delete_goal(goal_id: str) -> dict[str, Any]:
        if not svc.app.goals.delete(goal_id):
            raise HTTPException(404, "no such goal")
        svc.bus.publish({"kind": "goals"})
        return {"ok": True}

    # ------------------------------------------------------------------ reminders
    @app.get("/api/reminders", dependencies=dep)
    async def list_reminders(all: bool = False) -> list[dict[str, Any]]:  # noqa: A002
        """Active reminders and routines, soonest first; ``?all=1`` adds recently finished ones."""
        store = svc.app.reminders
        rows = store.list(None) if all else store.list("active") + store.list("paused")
        return [r.to_dict() for r in rows]

    @app.post("/api/reminders", dependencies=dep)
    async def create_reminder(body: ReminderBody) -> dict[str, Any]:
        try:
            item = svc.create_reminder(
                body.text,
                at=body.at,
                repeat=body.repeat,
                kind=body.kind,
                thread=body.thread,
                title=body.title,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        svc.vouch(body.text, thread=item.thread)
        return item.to_dict()

    @app.post("/api/reminders/{reminder_id}/fire", dependencies=dep)
    async def fire_reminder(reminder_id: str) -> dict[str, Any]:
        """Deliver it now instead of waiting for its time."""
        try:
            return svc.fire_reminder(reminder_id).to_dict()
        except KeyError as exc:
            raise HTTPException(404, "no such reminder") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.patch("/api/reminders/{reminder_id}", dependencies=dep)
    async def change_reminder(reminder_id: str, body: ReminderPatch) -> dict[str, Any]:
        """Change its words or its time, pause it or let it run again."""
        try:
            svc.shared_plan.apply(
                {"op": "routine_change", "id": reminder_id, **body.model_dump(exclude_none=True)}
            )
        except KeyError as exc:
            raise HTTPException(404, "no such reminder") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return svc.app.reminders.get(reminder_id).to_dict()  # type: ignore[union-attr]

    @app.delete("/api/reminders/{reminder_id}", dependencies=dep)
    async def cancel_reminder(reminder_id: str) -> dict[str, Any]:
        item = svc.cancel_reminder(reminder_id)
        if item is None:
            if svc.app.reminders.get(reminder_id) is None:
                raise HTTPException(404, "no such reminder")
            raise HTTPException(409, "already finished")
        return item.to_dict()

    # ------------------------------------------------------------------ triggers
    @app.get("/api/triggers", dependencies=dep)
    async def list_triggers() -> dict[str, Any]:
        """Triggers (active and cancelled), which kinds have their connector, and how the
        inbox watch is doing."""
        return svc.triggers_view()

    @app.post("/api/triggers", dependencies=dep)
    async def create_trigger(body: TriggerBody) -> dict[str, Any]:
        try:
            item = svc.create_trigger(
                body.kind,
                body.text,
                match=body.match,
                lead_minutes=body.lead_minutes,
                thread=body.thread,
                language=body.language,
                title=body.title,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        out = item.to_dict()
        if item.kind == "hook":
            out["url"] = svc.hook_url(item)
        return out

    @app.post("/api/triggers/{trigger_id}/fire", dependencies=dep)
    async def fire_trigger(trigger_id: str) -> dict[str, Any]:
        """Run it now with a sample occurrence, to see what it does."""
        try:
            return svc.test_trigger(trigger_id).to_dict()
        except KeyError as exc:
            raise HTTPException(404, "no such trigger") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.patch("/api/triggers/{trigger_id}", dependencies=dep)
    async def change_trigger(trigger_id: str, body: TriggerPatch) -> dict[str, Any]:
        """Change its words, its name or its lead time, pause it or let it run again."""
        try:
            item = svc.update_trigger(trigger_id, **body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if item is None:
            raise HTTPException(404, "no such trigger")
        return item.to_dict()

    @app.delete("/api/triggers/{trigger_id}", dependencies=dep)
    async def cancel_trigger(trigger_id: str) -> dict[str, Any]:
        item = svc.cancel_trigger(trigger_id)
        if item is None:
            if svc.app.triggers.get(trigger_id) is None:
                raise HTTPException(404, "no such trigger")
            raise HTTPException(409, "already cancelled")
        return item.to_dict()

    @app.post("/api/hooks/{trigger_id}")
    async def deliver_hook(trigger_id: str, request: Request) -> dict[str, Any]:
        """A trigger's webhook. No app token: the key in the URL is the credential, and a
        wrong id or key is a 404 either way. The body (up to 64 KB, JSON or text) is what
        the agent gets as context."""
        key = request.query_params.get("key") or request.headers.get("x-hook-key") or ""
        limit = 64 * 1024
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > limit:
            raise HTTPException(413, "body too large (64 KB max)")
        chunks: list[bytes] = []
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > limit:
                raise HTTPException(413, "body too large (64 KB max)")
            chunks.append(chunk)
        body = b"".join(chunks).decode("utf-8", errors="replace")
        try:
            item = svc.deliver_hook(trigger_id, key, body, request.headers.get("content-type", ""))
        except KeyError as exc:
            raise HTTPException(404, "not found") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(429, str(exc)) from exc
        return {"ok": True, "trigger": item.id, "fired": item.fired}

    # ------------------------------------------------------------------ memory
    @app.get("/api/memory", dependencies=dep)
    async def list_memory() -> list[dict[str, Any]]:
        if svc.app.memory is None:
            return []
        return [m.__dict__ for m in svc.app.memory.all(include_approval_feedback=True)]

    @app.post("/api/memory", dependencies=dep)
    async def add_memory(body: MemoryBody) -> dict[str, Any]:
        if svc.app.memory is None:
            raise HTTPException(400, "memory is disabled")
        item = svc.app.memory.add(body.content, body.category or "profile", source="user")
        svc.bus.publish({"kind": "memory"})
        return item.__dict__

    @app.delete("/api/memory/{memory_id}", dependencies=dep)
    async def forget_memory(memory_id: str) -> dict[str, Any]:
        if not svc.forget_memory(memory_id):
            raise HTTPException(404, "no such memory")
        return {"ok": True}

    @app.get("/api/interests", dependencies=dep)
    async def interests() -> list[dict[str, Any]]:
        """What the person cares about, most important first, with the evidence."""
        return svc.interests_view()

    @app.post("/api/interests", dependencies=dep)
    async def add_interest(body: InterestBody) -> dict[str, Any]:
        try:
            return svc.add_interest(body.topic, body.level)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.put("/api/interests/{memory_id}", dependencies=dep)
    async def set_interest(memory_id: str, body: InterestLevelBody) -> dict[str, Any]:
        """``level`` 1 (not interested) to 5 (very important); null leaves it to the evidence."""
        view = svc.set_interest(memory_id, body.level)
        if view is None:
            raise HTTPException(404, "no such interest")
        return view

    # Moving in from another assistant: read, look over, pick. See nanomuse/importer.py.
    @app.get("/api/import", dependencies=dep)
    async def import_state() -> dict[str, Any]:
        """``status`` none, reading (with ``done``/``total``), ready (with ``items``), failed."""
        return svc.imports.view() if svc.imports is not None else {"status": "none"}

    @app.post("/api/import", dependencies=dep)
    async def import_read(request: Request) -> dict[str, Any]:
        limit = 32 * 1024 * 1024
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > limit:
                raise HTTPException(413, "the files are too large (24 MB max)")
        try:
            body = ImportBody.model_validate_json(bytes(raw))
        except ValidationError as exc:
            raise HTTPException(400, "expected {origin, text, files}") from exc
        try:
            return svc.import_start(body.origin, body.text, [(f.name, f.data) for f in body.files])
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/import/apply", dependencies=dep)
    async def import_apply(body: ImportPick) -> dict[str, int]:
        """Take over the picked proposals; the rest is dropped."""
        try:
            return svc.import_apply(body.ids)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.delete("/api/import", dependencies=dep)
    async def import_discard() -> dict[str, Any]:
        if svc.imports is not None:
            svc.imports.discard()
        return {"ok": True}

    @app.post("/api/memory/tidy", dependencies=dep)
    async def tidy_memory(dry_run: bool = False) -> dict[str, Any]:
        """One tidy-up pass now (merge duplicates, drop non-facts); ``dry_run`` only plans."""
        try:
            return await svc.tidy_memory(dry_run=dry_run)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get("/api/memory/changes", dependencies=dep)
    async def memory_changes(limit: int = Query(30, ge=1, le=200)) -> list[dict[str, Any]]:
        """What tidy-ups and updates changed, newest first; each entry can be restored."""
        if svc.app.memory is None:
            return []
        return [c.to_dict() for c in svc.app.memory.history(limit)]

    @app.post("/api/memory/changes/{change_id}/restore", dependencies=dep)
    async def restore_memory_change(change_id: str) -> dict[str, Any]:
        if svc.app.memory is None:
            raise HTTPException(400, "memory is disabled")
        change = svc.app.memory.restore(change_id)
        if change is None:
            raise HTTPException(404, "no such change")
        svc.bus.publish({"kind": "memory"})
        return change.to_dict()

    # ------------------------------------------------------------------ rooms
    @app.get("/api/rooms", dependencies=dep)
    async def rooms() -> dict[str, Any]:
        """Tasks, ideas, triggers and saved posts as every device shows them."""
        return svc.rooms.view()

    @app.post("/api/rooms", dependencies=dep)
    async def change_rooms(body: dict[str, Any]) -> dict[str, Any]:
        """One change, the same ``op`` the other devices send (docs/cloud.md)."""
        try:
            changed = svc.shared_plan.apply({"device": "web", **body})["id"]
        except KeyError as exc:
            raise HTTPException(410, str(exc.args[0])) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"id": changed, "rooms": svc.rooms.view()}

    @app.get("/api/library", dependencies=dep)
    async def library(limit: int = Query(1000, ge=1, le=2000)) -> list[dict[str, Any]]:
        """The files with what is starred and the chat each one comes from."""
        return svc.rooms.files(limit)

    @app.get("/api/ideas", dependencies=dep)
    async def ideas(refresh: bool = False) -> dict[str, Any]:
        """The proposals the person has not answered (see also ``/api/rooms``)."""
        error = {}
        if refresh:
            try:
                await svc.refresh_ideas()
            except Exception as exc:  # noqa: BLE001
                logger.warning("ideas refresh failed: {}", exc)
                error = {"error": f"{type(exc).__name__}: {exc}"}
        data = svc.cached_ideas()
        return {**data, "ideas": svc.rooms.fresh(data["ideas"]), **error}

    # ------------------------------------------------------------------ activity / settings
    @app.get("/api/activity", dependencies=dep)
    async def activity(n: int = Query(100, ge=1, le=1000)) -> dict[str, Any]:
        return svc.activity(n)

    @app.get("/api/settings", dependencies=dep)
    async def get_settings() -> dict[str, Any]:
        return svc.settings_view()

    @app.put("/api/settings", dependencies=dep)
    async def put_settings(body: SettingsBody) -> dict[str, Any]:
        try:
            return svc.update_settings(body.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    # ------------------------------------------------------------------ files
    # ------------------------------------------------------------------ connections
    conn = svc.connections

    @app.get("/api/connections", dependencies=dep)
    async def get_connections() -> dict[str, Any]:
        return conn.view()

    @app.put("/api/connections/llm", dependencies=dep)
    async def put_llm(body: LLMBody) -> dict[str, Any]:
        try:
            return conn.set_llm(body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/connections/llm/test", dependencies=dep)
    async def test_llm() -> dict[str, Any]:
        return await conn.test_llm()

    @app.post("/api/llm/models", dependencies=dep)
    async def llm_models(body: LLMModelsBody) -> dict[str, Any]:
        """The models an endpoint offers (its /models, else the preset's catalogue); saves nothing."""
        try:
            return await conn.llm_models(body.model_dump())
        except ValueError as exc:  # an address with user:pass@ in it
            raise HTTPException(400, str(exc)) from exc

    # ------------------------------------------------------------------ endpoints (#294)
    @app.post("/api/connections/endpoints", dependencies=dep)
    async def add_endpoint(body: EndpointBody) -> dict[str, Any]:
        """A custom OpenAI-compatible endpoint added to the list: its models are asked for
        (``GET /models``) unless typed; 400 when there is neither, 409 for an address
        another endpoint already has."""
        try:
            return await conn.endpoints.add(body.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(_endpoint_status(exc), str(exc)) from exc

    def _endpoint_status(exc: ValueError) -> int:
        text = str(exc)
        if text.startswith("no endpoint"):
            return 404
        return 409 if text.startswith("that address is already") else 400

    @app.put("/api/connections/endpoints/{endpoint_id}", dependencies=dep)
    async def update_endpoint(endpoint_id: str, body: EndpointBody) -> dict[str, Any]:
        """Rename, change the key or the address, retype the models; the slots that use the
        endpoint follow a new address or key. 409 for an address another endpoint has."""
        try:
            return await conn.endpoints.update(endpoint_id, body.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(_endpoint_status(exc), str(exc)) from exc

    @app.delete("/api/connections/endpoints/{endpoint_id}", dependencies=dep)
    async def remove_endpoint(endpoint_id: str) -> dict[str, Any]:
        """The endpoint, its key and the hands, picture and clip slots that used it (back to
        automatic); 409 while the chat model answers through it."""
        try:
            if not conn.endpoints.remove(endpoint_id):
                raise HTTPException(404, "no such endpoint")
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"ok": True}

    @app.post("/api/connections/endpoints/{endpoint_id}/models", dependencies=dep)
    async def refresh_endpoint_models(endpoint_id: str) -> dict[str, Any]:
        """Ask the endpoint for its models again; the saved list stays when it does not answer."""
        try:
            return await conn.endpoints.refresh_models(endpoint_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    # ------------------------------------------------------------------ providers (contract C11)
    @app.get("/api/providers", dependencies=dep)
    async def providers(
        lang: str = Query("", max_length=10), region: str = Query("", max_length=10)
    ) -> dict[str, Any]:
        """The catalogue with what each slot uses, the union of what that covers, and one
        sentence per capability nothing covers (``lang``: en|zh; ``region``: cn|global)."""
        return svc.providers.view(lang=lang.strip().lower(), region=region.strip().lower())

    # ------------------------------------------------------------------ the ChatGPT sign-in
    def _chatgpt_http(exc: ChatGPTError) -> HTTPException:
        status = {"state_mismatch": 400, "bad_callback": 400, "no_login": 409}.get(exc.code, 502)
        return HTTPException(status, f"{exc.message} ({exc.code})")

    @app.post("/api/chatgpt/login", dependencies=dep)
    async def chatgpt_login() -> dict[str, Any]:
        """Start the Codex sign-in (the flow of ``nanomuse chatgpt login``) in the background:
        the page to open, where the callback is expected; the one under way when there is."""
        return await svc.chatgpt.login()

    @app.get("/api/chatgpt/status", dependencies=dep)
    async def chatgpt_status() -> dict[str, Any]:
        """The token store without the tokens; ``pending`` and ``url`` while a sign-in waits;
        ``error`` after one failed, until the next login."""
        return svc.chatgpt.status()

    @app.get("/api/chatgpt/usage", dependencies=dep)
    async def chatgpt_usage() -> dict[str, Any]:
        """What is left of the plan's usage windows, as OpenAI reports it (one request to
        chatgpt.com at most once a minute; ``limits`` null when it reports nothing)."""
        return await svc.chatgpt.usage()

    @app.post("/api/chatgpt/callback", dependencies=dep)
    async def chatgpt_callback(body: ChatGptCallbackBody) -> dict[str, Any]:
        """The callback address pasted from the browser's address bar, for a runtime the
        browser cannot reach on port 1455; a ``state`` that is not the pending login's is 400."""
        try:
            return svc.chatgpt.callback(body.url)
        except ChatGPTError as exc:
            raise _chatgpt_http(exc) from exc

    @app.post("/api/chatgpt/logout", dependencies=dep)
    async def chatgpt_logout() -> dict[str, Any]:
        """Forget the sign-in (and stop one under way); nothing is revoked upstream."""
        return await svc.chatgpt.logout()

    app.include_router(build_model_router(svc.roles), prefix="/models")

    @app.get("/api/models/roles", dependencies=dep)
    async def model_roles() -> dict[str, Any]:
        """The model for the chat and the one for the background, on every device."""
        return svc.roles.view()

    @app.put("/api/models/roles", dependencies=dep)
    async def put_model_role(body: ModelRoleBody) -> dict[str, Any]:
        try:
            return svc.roles.choose(body.role, body.source, body.model)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/models/page", dependencies=dep)
    async def models_page(standin: str = "", call: str = "") -> dict[str, Any]:
        """The page *Models*: every provider and every task, for the whole server."""
        return svc.models_page.opened(standin=standin == "1", call=call == "1")

    @app.post("/api/models/page", dependencies=dep)
    async def change_models_page(body: dict[str, Any]) -> dict[str, Any]:
        """One change (``op``); the page afterwards, with ``error`` when it was refused."""
        try:
            knows = {k: body.get(k) is True for k in ("standin", "call")}
            return await svc.models_page.act({**body, **knows})
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    async def _chatgpt_share(request: Request) -> None:
        """The key the account's other devices were given for this and for nothing else."""
        key = svc.app.vault.get(CHATGPT_SHARE_KEY) if svc.hub.providers.share_url() else ""
        if not key:
            raise HTTPException(404, "the ChatGPT sign-in is not shared")
        await bearer_check(str(key))(request)

    app.include_router(
        build_router(*svc.chatgpt.shared()[:3], _chatgpt_share, svc.chatgpt.shared()[3]),
        prefix="/chatgpt",
    )

    @app.put("/api/connections/embeddings", dependencies=dep)
    async def put_embeddings(body: EmbeddingsBody) -> dict[str, Any]:
        try:
            return conn.set_embeddings(body.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/connections/embeddings/test", dependencies=dep)
    async def test_embeddings() -> dict[str, Any]:
        return await conn.test_embeddings()

    @app.put("/api/connections/search", dependencies=dep)
    async def put_search(body: SearchBody) -> dict[str, Any]:
        try:
            return conn.set_search(body.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/sources", dependencies=dep)
    async def sources() -> dict[str, Any]:
        """What Puck may read, and when."""
        return conn.sources_view()

    @app.put("/api/sources", dependencies=dep)
    async def put_source(body: SourceBody) -> dict[str, Any]:
        try:
            return conn.set_source(body.id, body.reach)
        except KeyError as exc:
            raise HTTPException(404, "no such source") from exc

    @app.post("/api/sources/seen", dependencies=dep)
    async def sources_seen() -> dict[str, Any]:
        return conn.sources_seen()

    @app.put("/api/sources/keep", dependencies=dep)
    async def sources_keep(body: SourceKeepBody) -> dict[str, Any]:
        """For how many days what the iPhone told by itself stays: 0, 7, 30, 365, or -1."""
        try:
            svc.phone_inbox.set_keep(body.days)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return conn.sources_view()

    @app.post("/api/sources/forget", dependencies=dep)
    async def sources_forget(body: SourceForgetBody) -> dict[str, Any]:
        try:
            svc.phone_inbox.forget(body.id)
        except KeyError as exc:
            raise HTTPException(404, "no such source") from exc
        return conn.sources_view()

    @app.post("/api/connections/search/test", dependencies=dep)
    async def test_search() -> dict[str, Any]:
        return await conn.test_search()

    def check_connect_review(choice: ConnectReviewChoice | None) -> None:
        if choice is not None:
            view = svc.context_watch.view()
            if view["on_connect"] is None or choice.revision != view["revision"]:
                raise HTTPException(409, "Account or review settings changed. Reopen the form.")

    @app.put("/api/connections/email", dependencies=dep)
    async def put_email(body: EmailBody) -> dict[str, Any]:
        return conn.set_email(body.model_dump(exclude_none=True))

    @app.delete("/api/connections/email", dependencies=dep)
    async def delete_email() -> dict[str, Any]:
        return conn.disconnect_email()

    @app.post("/api/connections/email/test", dependencies=dep)
    async def test_email() -> dict[str, Any]:
        return await conn.test_email()

    @app.post("/api/connections/email/mailboxes", dependencies=dep)
    async def post_mailbox(body: MailboxBody) -> dict[str, Any]:
        try:
            view = conn.set_mailbox(body.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {**view, "test": await conn.test_email(" ".join(body.name.split()))}

    @app.delete("/api/connections/email/mailboxes/{name}", dependencies=dep)
    async def delete_mailbox(name: str) -> dict[str, Any]:
        view = conn.remove_mailbox(name)
        if view is None:
            raise HTTPException(404, "no such mailbox")
        return view

    @app.put("/api/connections/gui", dependencies=dep)
    async def set_gui(body: GuiBody) -> dict[str, Any]:
        try:
            return svc.connections.set_gui(body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/connections/gui/test", dependencies=dep)
    async def test_gui() -> dict[str, Any]:
        return await svc.connections.test_gui()

    @app.get("/api/connections/image", dependencies=dep)
    async def get_image() -> dict[str, Any]:
        return conn.media_view("image")

    @app.put("/api/connections/image", dependencies=dep)
    async def put_image(body: MediaBody) -> dict[str, Any]:
        try:
            return conn.set_media("image", body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/connections/video", dependencies=dep)
    async def get_video() -> dict[str, Any]:
        return conn.media_view("video")

    @app.put("/api/connections/video", dependencies=dep)
    async def put_video(body: MediaBody) -> dict[str, Any]:
        try:
            return conn.set_media("video", body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/hands", dependencies=dep)
    async def hands_status() -> dict[str, Any]:
        return svc.hands_view()

    @app.put("/api/connections/hands", dependencies=dep)
    async def set_hands(body: HandsBody) -> dict[str, Any]:
        try:
            return svc.connections.set_hands(body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/hands/stop", dependencies=dep)
    async def stop_hands() -> dict[str, Any]:
        return {"stopped": svc.stop_hands()}

    # ------------------------------------------------------------------ holds (C1)
    @app.get("/api/holds", dependencies=dep)
    async def holds_list() -> list[dict[str, Any]]:
        """The holds that are on: the person has the browser, the screen or the phone."""
        return svc.holds_view()

    @app.post("/api/holds", dependencies=dep)
    async def hold_open(body: HoldBody) -> dict[str, Any]:
        """Take over: the agent's actions of that kind in that chat wait for Done."""
        try:
            return svc.open_hold(body.thread, body.tool, body.reason or "")
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/holds/{hold_id}/done", dependencies=dep)
    async def hold_done(hold_id: str) -> dict[str, Any]:
        """Done: the hold goes off; the waiting tool looks again and continues."""
        try:
            return svc.done_hold(hold_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc

    # ------------------------------------------------------------------ the avatar studio
    def _studio_http(exc: StudioError) -> HTTPException:
        return HTTPException(409, str(exc))

    @app.get("/api/avatar", dependencies=dep)
    async def avatar_view() -> dict[str, Any]:
        """Whether a face can be drawn (an image model on the chat model's host), and the
        session under way if any."""
        return svc.avatar.view()

    @app.post("/api/avatar/begin", dependencies=dep)
    async def avatar_begin(body: AvatarBeginBody) -> dict[str, Any]:
        """A new session from a description: the card with the cost appears in the chat."""
        return await svc.avatar.begin(body.thread, body.description.strip(), body.style)

    @app.post("/api/avatar/start", dependencies=dep)
    async def avatar_start(body: AvatarSessionBody) -> dict[str, Any]:
        """The tap on *Draw*: four candidates (also *redraw*)."""
        try:
            return await svc.avatar.start(body.session)
        except StudioError as exc:
            raise _studio_http(exc) from exc

    @app.post("/api/avatar/choose", dependencies=dep)
    async def avatar_choose(body: AvatarSessionBody) -> dict[str, Any]:
        if body.index is None:
            raise HTTPException(422, "index is required")
        try:
            return await svc.avatar.choose(body.session, body.index)
        except StudioError as exc:
            raise _studio_http(exc) from exc

    @app.post("/api/avatar/cancel", dependencies=dep)
    async def avatar_cancel(body: AvatarSessionBody) -> dict[str, Any]:
        try:
            return svc.avatar.cancel(body.session)
        except StudioError as exc:
            raise _studio_http(exc) from exc

    @app.post("/api/avatar/moods", dependencies=dep)
    async def avatar_moods() -> dict[str, Any]:
        """*Redraw the poses* of the face the profile wears, from its idle still (and the
        clips, where the endpoint has a video model)."""
        try:
            return await svc.avatar.redraw_moods()
        except StudioError as exc:
            raise _studio_http(exc) from exc

    @app.get("/api/phone", dependencies=dep)
    async def phone_status() -> dict[str, Any]:
        view = svc.phone_view()
        if svc.phone.last_screen is not None:
            view["screen"] = svc.phone.last_screen.to_dict()
        return view

    # ------------------------------------------------------------------ cloud account & hub
    def _cloud_http(exc: CloudError) -> HTTPException:
        """A relay refusal as the app sees it: the sentence from :data:`nanomuse.cloud.MESSAGES`
        (the web app translates it) and the relay's code in a header, for apps that act on it."""
        return HTTPException(
            exc.status if exc.status >= 400 else 502,
            exc.describe(),
            headers={"X-Nanomuse-Code": exc.code or "error"},
        )

    @app.get("/api/cloud", dependencies=dep)
    async def cloud_status() -> dict[str, Any]:
        return svc.hub.account_view()

    @app.get("/api/cloud/config", dependencies=dep)
    async def cloud_config() -> dict[str, Any]:
        """The relay's public figures — the limit of a new account, whether sign-up is
        open, the links — so the app prints the relay's numbers, not its own (relay 0.15). An older relay or no relay: ``{}``."""
        try:
            return await svc.hub.cloud.config()
        except CloudError:
            return {}

    @app.post("/api/cloud/code", dependencies=dep)
    async def cloud_code(body: CloudCodeBody) -> dict[str, Any]:
        try:
            await svc.hub.request_code(body.identifier)
        except CloudError as exc:
            raise _cloud_http(exc) from exc
        return {"ok": True}

    @app.post("/api/cloud/verify", dependencies=dep)
    async def cloud_verify(body: CloudVerifyBody) -> dict[str, Any]:
        try:
            return await svc.hub.verify(body.identifier, body.code)
        except CloudError as exc:
            raise _cloud_http(exc) from exc

    @app.post("/api/cloud/login", dependencies=dep)
    async def cloud_login(body: CloudLoginBody) -> dict[str, Any]:
        try:
            return await svc.hub.login(body.identifier, body.password)
        except CloudError as exc:
            raise _cloud_http(exc) from exc

    @app.get("/api/nudges", dependencies=dep)
    async def nudges() -> dict[str, Any]:
        """A page from before build 26 asks here when to ask for a star on GitHub: never."""
        moments = {"signed_in": False, "tasks": [], "new_look": False}
        moments |= {"exhausted": False, "days_used": [], "goal_done": False}
        star = {"enabled": False, "moments": moments, "max_asks": 0}
        return {
            "policy": {"version": 1, "star": star},
            "fetched_at": None,
            "source": "default",
            "stale": False,
            "error": None,
        }

    @app.post("/api/cloud/password", dependencies=dep)
    async def cloud_password(body: CloudPasswordBody) -> dict[str, Any]:
        try:
            return await svc.hub.set_password(body.password, body.current)
        except CloudError as exc:
            raise _cloud_http(exc) from exc

    @app.get("/api/cloud/sessions", dependencies=dep)
    async def cloud_sessions() -> dict[str, Any]:
        try:
            return {"sessions": await svc.hub.sessions()}
        except CloudError as exc:
            raise _cloud_http(exc) from exc

    @app.delete("/api/cloud/sessions/{prefix}", dependencies=dep)
    async def cloud_revoke_session(prefix: str) -> dict[str, Any]:
        try:
            await svc.hub.revoke_session(prefix)
            return {"sessions": await svc.hub.sessions()}
        except CloudError as exc:
            raise _cloud_http(exc) from exc

    @app.post("/api/computer/key", dependencies=dep)
    async def computer_key(body: ComputerKeyBody) -> dict[str, Any]:
        """A key for the helper on the computer that asks: Puck's app fetches it when the person
        switches *Puck may use this computer* on, and again before it ends."""
        try:
            issued = await svc.hub.helpers.key(body.name.strip()[:60] or "computer")
        except CloudError as exc:
            raise _cloud_http(exc) from exc
        svc.app.audit.record("computer_key", name=body.name.strip()[:60])
        return issued

    @app.post("/api/cloud/sign-out-all", dependencies=dep)
    async def cloud_sign_out_all(body: CloudSignOutAllBody) -> dict[str, Any]:
        try:
            n = await svc.hub.sign_out_all(body.all)
        except CloudError as exc:
            raise _cloud_http(exc) from exc
        return {"signed_out": n, **svc.hub.account_view()}

    @app.get("/api/cloud/events", dependencies=dep)
    async def cloud_events(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
        try:
            return {"events": await svc.hub.events(limit)}
        except CloudError as exc:
            raise _cloud_http(exc) from exc

    @app.post("/api/cloud/delete", dependencies=dep)
    async def cloud_delete_account() -> dict[str, Any]:
        try:
            await svc.hub.delete_account()
        except CloudError as exc:
            raise _cloud_http(exc) from exc
        return svc.hub.account_view()

    @app.post("/api/cloud/sign-out", dependencies=dep)
    async def cloud_sign_out() -> dict[str, Any]:
        await svc.hub.sign_out()
        return svc.hub.account_view()

    @app.get("/api/cloud/me", dependencies=dep)
    async def cloud_me() -> dict[str, Any]:
        try:
            return await svc.hub.me()
        except CloudError as exc:
            raise _cloud_http(exc) from exc

    @app.post("/api/cloud/models", dependencies=dep)
    async def cloud_models(body: CloudModelsBody) -> dict[str, Any]:
        """*Use Puck Server models*: off, the account's models leave the automatic order
        of the hands, pictures and clips and the providers' listing; the sign-in stays.
        ``409 chat_on_cloud`` while the chat model is the account's."""
        try:
            return svc.hub.set_models(body.on)
        except CloudError as exc:
            raise _cloud_http(exc) from exc

    @app.post("/api/cloud/contribute", dependencies=dep)
    async def cloud_contribute() -> dict[str, Any]:
        """For a page or an app from before build 26: nothing is collected to train models any
        more, so whatever it asks for, the answer is off."""
        try:
            return await svc.hub.stop_contributing()
        except CloudError as exc:
            raise _cloud_http(exc) from exc

    @app.delete("/api/cloud/samples", dependencies=dep)
    async def cloud_delete_samples() -> dict[str, Any]:
        try:
            return {"deleted": await svc.hub.delete_samples()}
        except CloudError as exc:
            raise _cloud_http(exc) from exc

    # ------------------------------------------------------------------ conversation sync (contract C7)
    async def _sync_view() -> dict[str, Any]:
        return {**svc.sync.view(), "relay": await svc.sync.relay_state()}

    @app.get("/api/sync/state", dependencies=dep)
    async def sync_state() -> dict[str, Any]:
        """Data controls: the switch here, whether the account is signed in (``available``),
        the cursor, and the relay's own counts under ``relay`` (null when it cannot be asked)."""
        return await _sync_view()

    @app.put("/api/sync/state", dependencies=dep)
    async def sync_set_state(body: SyncStateBody) -> dict[str, Any]:
        """``{enabled}``: off tells the relay, which deletes everything stored for the account;
        on re-pushes this device's chats and pulls the others'. ``{side_chats}`` (C9, per
        device): on sends this device's side chats too and pulls the other devices' once
        from the start; off stops both and leaves what was synced where it is. ``{feed}``
        (per device): this device's Feed on the others and theirs here."""
        if body.enabled is None and body.side_chats is None and body.feed is None:
            raise HTTPException(400, "say enabled, side_chats or feed")
        try:
            if body.enabled is not None:
                await svc.sync.set_enabled(body.enabled)
            if body.side_chats is not None:
                svc.sync.set_side_chats(body.side_chats)
            if body.feed is not None:
                svc.sync.feed.set_enabled(body.feed)
        except CloudError as exc:
            raise _cloud_http(exc) from exc
        return await _sync_view()

    @app.post("/api/sync/delete", dependencies=dep)
    async def sync_delete() -> dict[str, Any]:
        """“Delete synced conversations”: the relay's store emptied; the switch and the local
        chats stay."""
        try:
            await svc.sync.delete_remote()
        except CloudError as exc:
            raise _cloud_http(exc) from exc
        return await _sync_view()

    @app.post("/api/sync/pull", dependencies=dep)
    async def sync_pull() -> dict[str, Any]:
        try:
            applied = await svc.sync.pull()
        except CloudError as exc:
            raise _cloud_http(exc) from exc
        return {"applied": applied, **svc.sync.view()}

    @app.post("/api/cloud/use-as-model", dependencies=dep)
    async def cloud_use_as_model(body: CloudModelBody) -> dict[str, Any]:
        try:
            return await svc.hub.use_as_model(body.model)
        except CloudError as exc:
            raise _cloud_http(exc) from exc

    # ------------------------------------------------------------------ coding agents
    def _coding_error(exc: CodingError) -> HTTPException:
        status = {
            "unknown_agent": 404,
            "no_session": 404,
            "no_device": 404,
            "device_offline": 409,
            "busy": 409,
            "not_installed": 412,
            "not_supported": 412,
            "usage": 400,
            "unknown_action": 400,
        }.get(exc.code, 502)
        return HTTPException(status, f"{exc.message} ({exc.code})")

    @app.get("/api/coding", dependencies=dep)
    async def coding_status(device: str = "") -> dict[str, Any]:
        """Installed agents and recent runs — here, or on another computer of the account."""
        try:
            if device:
                remote = await svc.coding.remote(device, "coding.agents", {})
                runs = await svc.coding.remote(device, "coding.runs", {})
                return {"device": device, **remote, **runs}
            # detection shells out to each CLI and walks its session folders: off the loop
            return {
                "agents": await asyncio.to_thread(svc.coding.agents),
                "runs": svc.coding.list_runs(),
            }
        except CodingError as exc:
            raise _coding_error(exc) from exc

    @app.get("/api/coding/sessions", dependencies=dep)
    async def coding_sessions(
        agent: str = "", limit: int = 30, workspace: str = "", device: str = ""
    ) -> dict[str, Any]:
        limit = max(1, min(limit, 200))
        args: dict[str, Any] = {"agent": agent, "limit": limit, "workspace": workspace}
        try:
            if device:
                return await svc.coding.remote(device, "coding.sessions", args)
            return {
                "sessions": await asyncio.to_thread(
                    svc.coding.sessions, agent or None, limit, workspace or None
                )
            }
        except CodingError as exc:
            raise _coding_error(exc) from exc

    @app.get("/api/coding/sessions/{agent}/{session_id}", dependencies=dep)
    async def coding_session(agent: str, session_id: str, device: str = "") -> dict[str, Any]:
        try:
            if device:
                return await svc.coding.remote(
                    device, "coding.session", {"agent": agent, "session_id": session_id}
                )
            return await asyncio.to_thread(svc.coding.session, agent, session_id)
        except CodingError as exc:
            raise _coding_error(exc) from exc

    @app.post("/api/coding/send", dependencies=dep)
    async def coding_send(body: CodingSendBody) -> dict[str, Any]:
        """A message into a coding agent's session; returns the run at once — follow it on
        the WebSocket (``kind: "coding"``) or poll ``/api/coding``."""
        try:
            if body.device:
                return await svc.coding.remote_send(
                    body.device,
                    {
                        "agent": body.agent,
                        "text": body.text,
                        "session_id": body.session_id,
                        "workspace": body.workspace,
                    },
                )
            return await svc.coding.send(
                body.agent, body.text, session_id=body.session_id, workspace=body.workspace
            )
        except CodingError as exc:
            raise _coding_error(exc) from exc

    @app.post("/api/coding/stop", dependencies=dep)
    async def coding_stop(body: CodingStopBody) -> dict[str, Any]:
        try:
            if body.device:
                return await svc.coding.remote(body.device, "coding.stop", {"run": body.run})
            return {"stopped": svc.coding.stop(body.run)}
        except CodingError as exc:
            raise _coding_error(exc) from exc

    @app.get("/api/hub", dependencies=dep)
    async def hub_status() -> dict[str, Any]:
        return svc.hub.view()

    @app.put("/api/hub", dependencies=dep)
    async def hub_update(body: HubBody) -> dict[str, Any]:
        try:
            if body.name is not None:
                await svc.hub.rename(body.name)
            if body.remote_control is not None:
                svc.hub.set_remote_control(body.remote_control)
            if body.enabled is not None:
                await svc.hub.set_enabled(body.enabled)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return svc.hub.view()

    @app.post("/api/hub/join", dependencies=dep)
    async def hub_join() -> dict[str, Any]:
        if not svc.hub.signed_in:
            raise HTTPException(401, "Sign in to Puck Server first.")
        await svc.hub.set_enabled(True)
        return svc.hub.view()

    @app.post("/api/hub/leave", dependencies=dep)
    async def hub_leave() -> dict[str, Any]:
        await svc.hub.set_enabled(False)
        return svc.hub.view()

    @app.post("/api/hub/refresh", dependencies=dep)
    async def hub_refresh() -> dict[str, Any]:
        if svc.hub.client is not None and svc.hub.client.connected.is_set():
            await svc.hub.client.request_devices()
        return svc.hub.view()

    @app.delete("/api/hub/devices/{device_id}", dependencies=dep)
    async def hub_forget(device_id: str) -> dict[str, Any]:
        try:
            await svc.hub.forget(device_id)
        except HubError as exc:
            raise HTTPException(502, exc.message) from exc
        return svc.hub.view()

    @app.post("/api/hub/ask", dependencies=dep)
    async def hub_ask(body: AskDeviceBody) -> dict[str, Any]:
        """The side chat addressed to a device (created if needed); with ``text``, the first
        message in it, which runs on that device."""
        device = svc.hub.device(body.device) or svc.hub.find(body.device)
        if device is None:
            raise HTTPException(404, f"no device matches '{body.device}'")
        thread = svc.hub.ask_device(str(device["id"]))
        event = None
        if body.text.strip():
            try:
                event = svc.send(thread.id, body.text)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
        return {"thread": thread.meta(), "event": event}

    @app.put("/api/connections/browser", dependencies=dep)
    async def put_browser(body: BrowserBody) -> dict[str, Any]:
        return conn.set_browser(body.enabled, body.captcha_help)

    @app.put("/api/connections/calendar", dependencies=dep)
    async def put_calendar(body: CalendarBody) -> dict[str, Any]:
        try:
            return conn.set_calendar(body.model_dump(exclude_none=True))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/connections/calendar/feeds", dependencies=dep)
    async def add_calendar_feed(body: CalendarFeedBody) -> dict[str, Any]:
        try:
            return await conn.add_calendar_feed(body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/connections/calendar/feeds/{name}", dependencies=dep)
    async def delete_calendar_feed(name: str) -> dict[str, Any]:
        if not conn.remove_calendar_feed(name):
            raise HTTPException(404, "no such calendar (feeds from config.toml are removed there)")
        return conn.view()["calendar"]

    @app.post("/api/connections/calendar/test", dependencies=dep)
    async def test_calendar() -> dict[str, Any]:
        return await conn.test_calendar()

    @app.get("/api/calendar", dependencies=dep)
    async def calendar(days: int = Query(2, ge=1, le=31), refresh: int = 0) -> dict[str, Any]:
        if refresh:
            await svc.app.calendar.refresh(force=True)
        else:
            await svc.app.calendar.refresh()
        return svc.calendar_view(days)

    @app.put("/api/connections/contacts", dependencies=dep)
    async def put_contacts(body: ContactsBody) -> dict[str, Any]:
        return conn.set_contacts(body.model_dump(exclude_none=True))

    @app.post("/api/connections/contacts/sources", dependencies=dep)
    async def add_contacts_source(body: ContactsSourceBody) -> dict[str, Any]:
        try:
            return await conn.add_contacts_source(body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/connections/contacts/import", dependencies=dep)
    async def import_contacts(
        request: Request, name: str = Query("", max_length=40)
    ) -> dict[str, Any]:
        """The text of a ``.vcf`` file as the request body (no multipart needed; 16 MB max,
        checked as it arrives: a larger file is refused before it is all in memory)."""
        limit = 16 * 1024 * 1024
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > limit:
            raise HTTPException(413, "the file is larger than 16 MB")
        chunks: list[bytes] = []
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > limit:
                raise HTTPException(413, "the file is larger than 16 MB")
            chunks.append(chunk)
        raw = b"".join(chunks)
        try:
            return await conn.import_contacts(name, raw.decode("utf-8", errors="replace"))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/connections/contacts/sources/{name}", dependencies=dep)
    async def delete_contacts_source(name: str) -> dict[str, Any]:
        if not conn.remove_contacts_source(name):
            raise HTTPException(
                404, "no such address book (sources from config.toml are removed there)"
            )
        return conn.view()["contacts"]

    @app.post("/api/connections/contacts/test", dependencies=dep)
    async def test_contacts() -> dict[str, Any]:
        return await conn.test_contacts()

    @app.get("/api/contacts", dependencies=dep)
    async def contacts(
        q: str = Query("", max_length=200), limit: int = Query(8, ge=1, le=50)
    ) -> dict[str, Any]:
        """Look people up as the agent does (``q`` empty: the first people alphabetically)."""
        book = svc.app.contacts
        people = (
            book.search(q, limit=limit)
            if q.strip()
            else sorted(book.contacts, key=lambda c: c.name.lower())[:limit]
        )
        return {"count": len(book), "people": [c.to_dict() for c in people]}

    # ------------------------------------------------------------------ skills
    @app.get("/api/skills", dependencies=dep)
    async def skills() -> dict[str, Any]:
        return svc.skills_view()

    @app.get("/api/skills/{name}", dependencies=dep)
    async def skill(name: str) -> dict[str, Any]:
        view = svc.skill_view(name)
        if view is None:
            raise HTTPException(404, "no such skill")
        return view

    @app.put("/api/skills/{name}", dependencies=dep)
    async def put_skill(name: str, body: SkillBody) -> dict[str, Any]:
        """Write one of your skills from the text of its SKILL.md (a built-in of the same
        name is replaced by it)."""
        try:
            return svc.save_skill(body.content, name=name)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, f"could not write the skill: {exc}") from exc

    @app.delete("/api/skills/{name}", dependencies=dep)
    async def delete_skill(name: str) -> dict[str, Any]:
        if not svc.remove_skill(name):
            raise HTTPException(
                404, "no such skill of yours (built-in skills are switched off, not removed)"
            )
        return svc.skills_view()

    @app.post("/api/skills/{name}/enabled", dependencies=dep)
    async def skill_enabled(name: str, body: SkillEnabledBody) -> dict[str, Any]:
        view = svc.set_skill_enabled(name, body.enabled)
        if view is None:
            raise HTTPException(404, "no such skill")
        return view

    @app.post("/api/skills/import", dependencies=dep)
    async def import_skill(body: SkillImportBody) -> dict[str, Any]:
        try:
            return await svc.import_skill(body.url)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 — a network error, reported as such
            raise HTTPException(502, f"could not fetch the skill: {exc}") from exc

    @app.post("/api/connections/mcp", dependencies=dep)
    async def add_mcp(body: MCPBody) -> dict[str, Any]:
        check_connect_review(body.review)
        try:
            return await conn.add_mcp(body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(502, str(exc)) from exc

    @app.delete("/api/connections/mcp/{name}", dependencies=dep)
    async def remove_mcp(name: str) -> dict[str, Any]:
        if not await conn.remove_mcp(name):
            raise HTTPException(404, "no such server (servers from config.toml are removed there)")
        return {"ok": True}

    @app.put("/api/connections/mcp/{name}/share", dependencies=dep)
    async def share_mcp(name: str, body: ShareBody) -> dict[str, Any]:
        """On every device of the account (``{"on": true}``), or on this one alone."""
        try:
            return await conn.share_mcp(name, body.on)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except CloudError as exc:
            raise HTTPException(502, str(exc)) from exc

    @app.get("/api/connectors", dependencies=dep)
    async def connectors_list(request: Request) -> dict[str, Any]:
        return await conn.connectors_list(request.headers.get("host", ""))

    @app.post("/api/connectors/{connector_id}", dependencies=dep)
    async def connect_service(
        connector_id: str, body: ConnectorBody, request: Request, response: Response
    ) -> dict[str, Any]:
        # only the browser that starts a sign-in can finish it
        if body.window:
            session = conn.handovers.begin()
        else:
            session = request.cookies.get(SIGN_IN_COOKIE) or secrets.token_urlsafe(24)
            if conn.handovers.waits(session):  # that one belongs to a sign-in from a window
                session = secrets.token_urlsafe(24)
        origin = request.headers.get("origin", "")
        try:
            out = await conn.connect_service(
                connector_id, **body.model_dump(exclude={"window"}), origin=origin, session=session
            )
        except KeyError as exc:
            raise HTTPException(404, "no such connector") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except (SignInFailed, ConnectFailed) as exc:
            logger.warning("connector {}: {} {}", connector_id, exc.reason, exc)
            raise HTTPException(502, exc.text) from exc
        except RuntimeError as exc:
            raise HTTPException(502, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - whatever the vendor's sign-in answered
            logger.warning("connector {}: {}", connector_id, exc)
            raise HTTPException(502, f"The service did not let us sign in: {exc}") from exc
        if "sign_in" in out:
            response.set_cookie(
                SIGN_IN_COOKIE,
                session,
                max_age=1800,
                path="/api/connectors",
                httponly=True,
                samesite="lax",
                secure=origin.startswith("https://"),
            )
        return out

    @app.post("/api/connectors/sign-in/code", dependencies=dep)
    async def connector_code(body: SignInCodeBody, request: Request) -> dict[str, Any]:
        """The window that began a sign-in enters the code the browser shows at its end."""
        try:
            session = request.cookies.get(SIGN_IN_COOKIE, "")
            return {"connected": await conn.finish_elsewhere(body.code, session)}
        except SignInFailed as exc:
            logger.warning("connector sign-in: {} {}", exc.reason, exc)
            raise HTTPException(400, exc.text) from exc
        except Exception as exc:  # noqa: BLE001 - the person sees that it failed and retries
            logger.warning("connector sign-in: {}", exc)
            raise HTTPException(502, SignInFailed("other").text) from exc

    @app.get(BLUESKY_METADATA, include_in_schema=False)
    async def bluesky_metadata(request: Request) -> dict[str, Any]:
        """Who this Puck is, for Bluesky's sign-in server: a name, addresses and a public key.
        Without the app's token, and only at an address somebody signed in from."""
        said = svc.app.sign_ins.social.metadata(request.headers.get("host", "").lower())
        if said is None:
            raise HTTPException(404)
        return said

    @app.get("/api/connectors/oauth/callback", include_in_schema=False)
    @app.get("/api/connectors/oauth/{issuer}/callback", include_in_schema=False)
    async def connector_callback(request: Request, issuer: str = "") -> RedirectResponse:
        """The vendor sends the browser back here. Without the app's token, so it takes the
        cookie of the browser that started and the state only the vendor was given."""
        session = request.cookies.get(SIGN_IN_COOKIE)
        if shown := conn.returned_elsewhere(str(request.url), session or ""):
            # the vendor's code leaves the address bar, and no cache keeps ours
            return RedirectResponse(shown, 303, headers={"Cache-Control": "no-store"})
        if not session:
            conn.sign_in_failure = SignInFailed("session")
        else:
            try:
                done = await conn.finish_sign_in(str(request.url), session)
                return RedirectResponse(f"/?connector={quote(done)}#connections", 303)
            except SignInFailed as exc:
                logger.warning("connector sign-in: {} {}", exc.reason, exc)
            except Exception as exc:  # noqa: BLE001 - the person sees that it failed and retries
                logger.warning("connector sign-in: {}", exc)
                conn.sign_in_failure = SignInFailed("other")
        return RedirectResponse("/?connector=failed#connections", 303)

    @app.get("/api/vault", dependencies=dep)
    async def vault_names() -> list[str]:
        return svc.app.vault.names()

    @app.put("/api/vault/{name}", dependencies=dep)
    async def vault_set(name: str, body: SecretBody) -> list[str]:
        try:
            return conn.set_secret(name, body.value)
        except Exception as exc:  # noqa: BLE001 - VaultError on a bad name
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/vault/{name}", dependencies=dep)
    async def vault_delete(name: str) -> dict[str, Any]:
        if not conn.delete_secret(name):
            raise HTTPException(404, "no such secret")
        return {"ok": True}

    @app.post("/api/onboarded", dependencies=dep)
    async def onboarded(body: OnboardedBody) -> dict[str, Any]:
        """The first run is complete. With a model there, the first feed day is written in
        the background right away (contract C5); ``feed_started`` says whether it was."""
        conn.set_onboarded(body.done)
        started = svc.first_feed_day() if body.done else False
        return {"onboarded": body.done, "feed_started": started}

    # ------------------------------------------------------------------ the first conversation (C4)
    @app.get("/api/firstrun", dependencies=dep)
    async def firstrun_state(lang: str = Query("", max_length=10)) -> dict[str, Any]:
        """Where the first conversation stands, the chips for the chooser, and the three
        lines the app speaks first in ``lang`` (``en`` or ``zh``; the opening's own language
        when empty)."""
        return svc.firstrun_view(lang, intro=True)

    @app.post("/api/firstrun/start", dependencies=dep)
    async def firstrun_start(body: FirstRunStartBody) -> dict[str, Any]:
        """Start was pressed: the main chat is bound as the first conversation and the
        setup counts as finished (as ``POST /api/onboarded`` does)."""
        return svc.start_first_conversation(body.lang)

    @app.post("/api/firstrun/pick", dependencies=dep)
    async def firstrun_pick(body: FirstRunPickBody) -> dict[str, Any]:
        """A chip was picked: the name is saved now; the web sends it as the person's
        message next, and the model's reply is its first as itself."""
        name = " ".join(body.name.split())[:MAX_NAME].strip()
        if not name:
            raise HTTPException(400, "name is required")
        try:
            return svc.pick_first_name(name)
        except LookupError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/firstrun/dismiss", dependencies=dep)
    async def firstrun_dismiss() -> dict[str, Any]:
        """The person moved on: the chooser goes, the first conversation counts as over."""
        return svc.dismiss_first_chooser()

    # ------------------------------------------------------------------ browser view
    @app.get("/api/browser/{thread_id}/frames/{frame_id}.jpg", dependencies=dep_or_signed)
    async def browser_frame(thread_id: str, frame_id: str) -> Response:
        jpeg = svc.ui.browser_frame(thread_id, frame_id)
        if jpeg is None:
            raise HTTPException(404, "that frame is gone")
        return Response(
            content=jpeg,
            media_type="image/jpeg",
            headers={"Cache-Control": "private, no-store"},
        )

    @app.post("/api/browser/{thread_id}/control", dependencies=dep)
    async def browser_control(thread_id: str, body: BrowserControlBody) -> dict[str, Any]:
        _thread_or_404(thread_id)
        try:
            return await svc.browser_control(thread_id, body.model_dump(exclude_none=True))
        except LookupError as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - playwright raises many error types
            raise HTTPException(502, f"browser error: {str(exc).splitlines()[0][:200]}") from exc

    async def _browser_call(call: Awaitable[dict[str, Any]]) -> dict[str, Any]:
        try:
            return await call
        except LookupError as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - playwright raises many error types
            # the first line only: what follows can quote the call
            raise HTTPException(502, f"browser error: {str(exc).splitlines()[0][:200]}") from None

    @app.get("/api/browser/{thread_id}/page", dependencies=dep)
    async def browser_page(thread_id: str) -> dict[str, Any]:
        _thread_or_404(thread_id)
        return await _browser_call(svc.browser_page(thread_id))

    @app.post("/api/browser/{thread_id}/page", dependencies=dep)
    async def browser_page_action(thread_id: str, body: BrowserPageBody) -> dict[str, Any]:
        _thread_or_404(thread_id)
        return await _browser_call(svc.browser_page_action(thread_id, body.model_dump()))

    @app.post("/api/browser/{thread_id}/captcha", dependencies=dep)
    async def browser_captcha(thread_id: str) -> dict[str, Any]:
        """The button of the person who has the page: help me with this captcha."""
        _thread_or_404(thread_id)
        return await _browser_call(svc.browser_captcha(thread_id))

    @app.post("/api/browser/{thread_id}/captcha/listen", dependencies=dep)
    async def browser_captcha_listen(
        thread_id: str, body: CaptchaListenBody, response: Response
    ) -> dict[str, Any]:
        """The captcha's recording for the person who has the page, never stored."""
        _thread_or_404(thread_id)
        response.headers["Cache-Control"] = "private, no-store"
        return await _browser_call(svc.browser_captcha_listen(thread_id, body.another))

    @app.post("/api/browser/{thread_id}/captcha/answer", dependencies=dep)
    async def browser_captcha_answer(thread_id: str, body: CaptchaAnswerBody) -> dict[str, Any]:
        _thread_or_404(thread_id)
        return await _browser_call(svc.browser_captcha_answer(thread_id, body.text))

    @app.get("/api/browser-sites", dependencies=dep)
    async def browser_sites() -> dict[str, Any]:
        return await _browser_call(svc.browser_sites())

    @app.delete("/api/browser-sites/{site}", dependencies=dep)
    async def browser_sign_out(site: str) -> dict[str, Any]:
        return await _browser_call(svc.browser_sign_out(site))

    # ------------------------------------------------------------------ the password vault
    @app.get("/api/tresor", dependencies=dep)
    async def tresor_view() -> dict[str, Any]:
        try:
            return await svc.tresor_view()
        except TresorError as exc:
            return {"available": True, "error": exc.code}

    @app.post("/api/tresor", dependencies=dep)
    async def tresor_person(body: dict[str, Any]) -> dict[str, Any]:
        """A message the person's browser sealed for the guard, and its sealed answer. This key
        lets anybody send one; it takes the guard's own pairing to have it obeyed."""
        if svc.tresor is None:
            raise HTTPException(404, "no password vault")
        try:
            return await svc.tresor.person(sealed_message(body))
        except TresorError as exc:
            raise HTTPException(409, exc.code) from exc

    # ------------------------------------------------------------------ confirming by hand
    @app.get("/api/confirm", dependencies=dep)
    async def confirm_view() -> dict[str, Any]:
        return await svc.confirm.view()

    @app.post("/api/confirm", dependencies=dep)
    async def confirm_person(body: dict[str, Any]) -> dict[str, str]:
        """A message a person's device sealed for this server, and its sealed answer. This key
        lets anybody send one; it takes a proof to have a step or a change confirmed."""
        try:
            return await svc.confirm.person(sealed_message(body))
        except (ConfirmError, TresorError) as exc:
            raise HTTPException(409, exc.code) from exc

    # ------------------------------------------------------------------ the CLI bridge
    # Not behind the app token: a command the agent runs holds a call token instead, minted
    # for it alone by the shell tool and good while it runs (nanomuse.bridge).
    def _bridge_token(request: Request) -> str | None:
        return request.headers.get("x-nanomuse-bridge") or None

    @app.get("/api/bridge/tools")
    async def bridge_tools(request: Request) -> dict[str, Any]:
        if svc.bridge.tokens.get(_bridge_token(request)) is None:
            raise HTTPException(401, "the call token is missing, unknown or expired")
        return {"ok": True, "tools": svc.bridge.device_tools()}

    @app.post("/api/bridge/{kind}")
    async def bridge_call(kind: str, request: Request) -> dict[str, Any]:
        try:
            body = await request.json()
        except ValueError as exc:
            raise HTTPException(400, "the request body must be JSON") from exc
        if not isinstance(body, dict):
            raise HTTPException(400, "the request body must be a JSON object")
        try:
            return await svc.bridge.handle(_bridge_token(request), kind, body)
        except BridgeError as exc:
            raise HTTPException(exc.status, exc.message) from exc

    # ------------------------------------------------------------------ push
    @app.get("/api/push", dependencies=dep)
    async def push_view() -> dict[str, Any]:
        return svc.push.view()

    @app.post("/api/push/subscribe", dependencies=dep)
    async def push_subscribe(body: PushSubscribeBody, request: Request) -> dict[str, Any]:
        try:
            svc.push.subscribe(body.subscription, ua=request.headers.get("user-agent", ""))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return svc.push.view()

    @app.post("/api/push/unsubscribe", dependencies=dep)
    async def push_unsubscribe(body: PushUnsubscribeBody) -> dict[str, Any]:
        svc.push.unsubscribe(body.endpoint)
        return svc.push.view()

    @app.post("/api/push/test", dependencies=dep)
    async def push_test() -> dict[str, Any]:
        return await svc.push.test(svc.profile.name)

    @app.get("/api/feed", dependencies=dep)
    async def feed(limit: int = Query(60, ge=1, le=500)) -> list[dict[str, Any]]:
        return svc.feed(limit)

    @app.get("/api/feed/posts", dependencies=dep)
    async def feed_posts() -> dict[str, Any]:
        return svc.feed_view()

    @app.get("/api/feed/watches", dependencies=dep)
    async def public_watches() -> dict[str, Any]:
        return svc.context_watch.watches.view()

    def change_watch(body: BaseModel, watch_id: str = "") -> dict[str, Any]:
        try:
            return svc.context_watch.watches.configure(watch_id=watch_id, **body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.put("/api/feed/watches", dependencies=dep)
    async def toggle_watches(body: PublicWatchToggle) -> dict[str, Any]:
        if body.enabled is None and body.share_public_updates is None:
            raise HTTPException(400, "Choose a setting to change.")
        return change_watch(body)

    @app.post("/api/feed/watches", dependencies=dep)
    async def add_watch(body: PublicWatchAdd) -> dict[str, Any]:
        return change_watch(body)

    @app.patch("/api/feed/watches/{watch_id}", dependencies=dep)
    async def edit_watch(watch_id: str, body: PublicWatchAction) -> dict[str, Any]:
        return change_watch(body, watch_id)

    @app.get("/api/feed/context", dependencies=dep)
    async def context_watch() -> dict[str, Any]:
        return svc.context_watch.view()

    @app.get("/api/feed/context/resources", dependencies=dep)
    async def context_resources() -> list[dict[str, str]]:
        return await svc.context_watch.resources()

    @app.put("/api/feed/context", dependencies=dep)
    async def set_context_watch(body: ContextWatchBody) -> dict[str, Any]:
        try:
            return svc.context_watch.configure(**body.model_dump())
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    def check_feed_revision(revision: str | None) -> None:
        if revision is not None and (
            not revision or svc.feed_revision(svc.feed_posts()) != revision
        ):
            raise HTTPException(409, "The account or Feed instructions changed. Please try again.")

    @app.put("/api/feed/instructions", dependencies=dep)
    async def feed_instructions(body: FeedInstructionsBody) -> dict[str, Any]:
        check_feed_revision(body.revision)
        try:
            data = svc.set_feed_instructions(
                body.instructions,
                daily=body.daily,
                time=body.time,
                followups=body.followups,
                followup_push=body.followup_push,
                chat_followups=body.chat_followups,
                on_change=body.on_change,
                discover=body.discover,
            )
            return svc.feed_view(data)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.put("/api/feed/followups/{key}", dependencies=dep)
    async def hide_followup(key: str, choice: Literal["tomorrow", "dismiss"]) -> dict[str, bool]:
        svc.hide_followup(key, choice == "tomorrow")
        return {"ok": True}

    @app.post("/api/feed/posts/refresh", dependencies=dep)
    async def feed_refresh(
        prepare_only: bool = False, body: FeedRefreshBody | None = None
    ) -> dict[str, Any]:
        revision = body.revision if body else None
        check_feed_revision(revision)
        try:
            data = await svc.write_feed_posts(prepare_only=prepare_only)
        except Exception as exc:  # noqa: BLE001 — the model may be down; the app shows why
            data = svc.feed_posts()
            data["error"] = f"{type(exc).__name__}: {exc}"
        check_feed_revision(revision)
        return svc.feed_view(data)

    @app.post("/api/feed/discovery", dependencies=dep)
    async def feed_look() -> dict[str, Any]:
        """Look around for new finds now. The answer comes at once; the `feed_posts` frame says
        when the round is over."""
        try:
            return svc.discovery.look_now()
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/feed/discovery/told", dependencies=dep)
    async def feed_told(body: FeedToldBody) -> dict[str, int]:
        """What another writer has reported already and must not come again."""
        items = [i if isinstance(i, str) else i.model_dump() for i in body.items]
        return {"adopted": svc.discovery.adopt(items, feed=body.feed)}

    @app.put("/api/feed/posts/{post_id}/handled", dependencies=dep)
    async def feed_handled(post_id: str) -> dict[str, bool]:
        if not svc.handle_preparation(post_id):
            raise HTTPException(404, "no such preparation")
        return {"ok": True}

    @app.put("/api/feed/posts/{post_id}/liked", dependencies=dep)
    async def feed_like(post_id: str, body: FeedLikeBody) -> dict[str, bool]:
        """A like, or none, on a post of this device or another's; it shows on every device."""
        if not svc.set_feed_like(post_id, body.liked):
            raise HTTPException(404, "no such post")
        return {"ok": True}

    @app.delete("/api/feed/posts/{post_id}", dependencies=dep)
    async def feed_delete(post_id: str) -> dict[str, Any]:
        """A post of this device, or one another device wrote: that one goes everywhere."""
        try:
            if not svc.delete_feed_post(post_id) and not await svc.sync.feed.delete(post_id):
                raise HTTPException(404, "no such post")
        except CloudError as exc:
            raise _cloud_http(exc) from exc
        return {"ok": True}

    @app.post("/api/tick", dependencies=dep)
    async def tick() -> dict[str, Any]:
        """Run the scheduler's pass now — the phone's alarm calls this when the process was
        asleep — and say when the next wake is due."""
        svc.wake()
        await asyncio.sleep(0)
        when = svc.next_wake_at()
        return {"ok": True, "next_wake_at": when.isoformat(timespec="seconds") if when else None}

    @app.get("/api/upcoming", dependencies=dep)
    async def upcoming() -> dict[str, Any]:
        return svc.upcoming()

    @app.get("/api/spaces", dependencies=dep)
    def list_spaces() -> list[dict[str, Any]]:
        return scan_spaces(svc.workspace())

    @app.get("/api/files", dependencies=dep)
    async def list_files(limit: int = Query(200, ge=1, le=2000)) -> list[dict[str, Any]]:
        return svc.list_files(limit)

    @app.post("/api/files/upload", dependencies=dep)
    async def upload_file(
        request: Request,
        name: str = Query(..., min_length=1, max_length=255),
        voice: bool = Query(False),
    ) -> dict[str, Any]:
        """A file to attach to a message: the bytes as the request body (no multipart),
        the file name in ``name``. Lands in ``attachments/<date>/`` in the workspace;
        the reply is what to put in ``files`` when sending. ``voice``: a voice message's
        recording, kept beside the files."""
        limit = svc.settings.server.max_upload_mb * 1024 * 1024
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > limit:
            raise HTTPException(
                413, f"the file is larger than {svc.settings.server.max_upload_mb} MB"
            )
        chunks: list[bytes] = []
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > limit:
                raise HTTPException(
                    413, f"the file is larger than {svc.settings.server.max_upload_mb} MB"
                )
            chunks.append(chunk)
        if total == 0:
            raise HTTPException(400, "empty file")
        try:
            return svc.save_upload(name, b"".join(chunks), voice=voice).model_dump()
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/data/export", dependencies=dep_or_signed)
    async def export_data() -> Response:
        """The agent's data as one zip (parity note 37): what the runtime keeps about the
        person and about its own work, and never a credential. The reply is the file itself,
        so a browser on another machine gets it. Private snapshot files are removed first."""
        data = await asyncio.to_thread(
            data_export.agent_data_zip,
            svc.settings.data_dir,
            databases=svc.data_export_sources(),
        )
        return Response(
            data,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{data_export.filename()}"',
                "Cache-Control": "private, no-store",
            },
        )

    @app.get("/api/file-title/{path:path}", dependencies=dep)
    async def file_title(path: str) -> dict[str, str]:
        try:
            return {"title": await asyncio.to_thread(svc.file_title, path)}
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    @app.get("/api/files/{path:path}", dependencies=dep_or_signed)
    async def get_file(path: str, download: bool = False) -> Response:
        try:
            target = svc.resolve_workspace_path(path)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        if not target.is_file():
            raise HTTPException(404, "no such file")
        media = file_mime(target)
        if media is None or target.suffix.lower() in (
            ".md",
            ".txt",
            ".log",
            ".csv",
            ".json",
            ".py",
        ):
            media = (
                "text/plain; charset=utf-8"
                if target.suffix.lower() != ".json"
                else "application/json"
            )
        headers: dict[str, str] = {}
        if media.startswith("text/html") or media == "image/svg+xml":
            # Agent-written pages get an opaque origin and stay static: allowing script would
            # let it exfiltrate through a self-navigation, which CSP cannot reliably block.
            headers["Content-Security-Policy"] = ARTIFACT_CSP
            headers["Referrer-Policy"] = "no-referrer"
        # A space is edited in place. Reopening even an old page must read its latest bytes.
        match path.split("/"):
            case ["spaces", name, "index.html"] if valid_space_name(name):
                headers["Cache-Control"] = "private, no-store"
        # ``filename=`` lets Starlette write the Content-Disposition header itself, which
        # encodes a name that is not ASCII (报告.txt) instead of failing on it.
        save_as = target.name if download else None
        if apart.on():
            try:
                file = await asyncio.to_thread(open_checked, target)
            except OSError as exc:
                raise HTTPException(404, "no such file") from exc
            return OpenFileResponse(file, media_type=media, headers=headers, filename=save_as)
        return FileResponse(target, media_type=media, headers=headers, filename=save_as)

    # ------------------------------------------------------------------ websocket
    @app.websocket("/ws")
    async def websocket(ws: WebSocket) -> None:
        if "token" in ws.query_params:
            # ``?token=`` lands in access logs: taken until 0.1.32, refused now. The socket is
            # accepted for a moment so the client reads why (an older app sees 4401 either way).
            await ws.accept()
            with contextlib.suppress(WebSocketDisconnect, RuntimeError):
                await ws.send_json(
                    {"kind": "error", "code": "legacy_token", "message": LEGACY_TOKEN_MESSAGE}
                )
                await ws.close(code=4401, reason="legacy_token")
            return
        await ws.accept()
        if svc.token and not await _ws_first_frame_auth(ws, svc.token):
            # who left before signing in cannot be told any more
            with contextlib.suppress(WebSocketDisconnect, RuntimeError):
                await ws.close(code=4401)
            return
        queue = svc.bus.subscribe()
        conn_id = f"ws-{uuid.uuid4().hex[:8]}"
        # one writer for this socket: the pump and the device requests share it
        lock = asyncio.Lock()

        async def send(msg: dict[str, Any]) -> None:
            async with lock:
                await ws.send_json(msg)

        async def pump() -> None:
            while True:
                msg = await queue.get()
                await send(msg)

        pump_task: asyncio.Task[None] | None = None
        try:
            await send({"kind": "hello", "state": svc.state()})
            pump_task = asyncio.create_task(pump())
            while True:
                data = await ws.receive_json()
                if not isinstance(data, dict):
                    await send({"kind": "error", "error": "expected a JSON object"})
                    continue
                await _handle_ws_message(svc, ws, data, conn_id=conn_id, send=send)
        except WebSocketDisconnect:
            pass
        except Exception as exc:  # noqa: BLE001
            logger.debug("websocket closed: {}", exc)
        finally:
            svc.bus.unsubscribe(queue)
            svc.phone.detach(conn_id)
            if pump_task is not None:
                pump_task.cancel()
                await asyncio.gather(pump_task, return_exceptions=True)

    @app.websocket("/ws/notices")
    async def notices(ws: WebSocket) -> None:
        """What a subscribed browser would get as Web Push, for a window without a push service."""
        await ws.accept()
        if svc.token and not await _ws_first_frame_auth(ws, svc.token):
            with contextlib.suppress(WebSocketDisconnect, RuntimeError):
                await ws.close(code=4401)
            return
        serving = asyncio.create_task(
            svc.push.notices.serve(ws.send_json, svc.bus, lambda: svc.rooms.badge()["waiting"])
        )
        try:
            while True:  # nothing is expected; this is how a closed window is noticed
                await ws.receive()
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            serving.cancel()
            # not `gather`: cancelled while it waits, it raises an error of its own, which
            # nobody up there takes for the end they asked for
            await asyncio.wait({serving})
            if not serving.cancelled():
                serving.exception()  # it could not send any more

    # ------------------------------------------------------------------ static SPA
    if STATIC_DIR.is_dir():
        from fastapi.staticfiles import StaticFiles

        # nanoMuse: the avatars are WebP; older Python mimetypes tables do not know it
        mimetypes.add_type("image/webp", ".webp")

        class HashedAssets(StaticFiles):
            """The build's files under /assets carry a content hash in their names.

            A new build gets new names, so a browser may keep a copy for a year without
            ever asking again; index.html (``no-cache``) is what names the current set.
            """

            def file_response(
                self,
                full_path: str | os.PathLike[str],
                stat_result: os.stat_result,
                scope: Scope,
                status_code: int = 200,
            ) -> Response:
                response = super().file_response(full_path, stat_result, scope, status_code)
                response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
                return response

        assets = STATIC_DIR / "assets"
        if assets.is_dir():
            app.mount("/assets", HashedAssets(directory=assets), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa(full_path: str) -> Response:
            if full_path.startswith("api/"):
                # a wrong API path is an error, not the app's HTML with a 200 — clients
                # (and people with curl) see what happened
                raise HTTPException(404, f"no such endpoint: /{full_path}")
            candidate = (STATIC_DIR / full_path).resolve() if full_path else None
            if candidate and STATIC_DIR.resolve() in candidate.parents and candidate.is_file():
                if candidate.name == "sw.js":
                    # the service worker: always revalidated, so a new build reaches phones
                    return FileResponse(
                        candidate,
                        media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"},
                    )
                return FileResponse(candidate)
            index = STATIC_DIR / "index.html"
            if index.is_file():
                return FileResponse(index, headers={"Cache-Control": "no-cache"})
            raise HTTPException(404)

    else:

        @app.get("/", include_in_schema=False)
        async def no_frontend() -> Response:
            return JSONResponse(
                {
                    "message": "Puck API is running, but the web app is not built. "
                    "Run `cd web && npm install && npm run build` or use the CLI (`nanomuse chat`).",
                }
            )

    install_channels(app, svc, dep)  # /api/channels — Feishu, DingTalk, WeCom, Telegram
    return app


WS_AUTH_TIMEOUT_S = 10.0
"""How long a fresh socket has to send ``{"kind": "auth", "token": …}`` before it is closed."""


async def _ws_first_frame_auth(ws: WebSocket, token: str) -> bool:
    """The first frame on a socket opened without ``?token=`` carries the token, so it never
    appears in a URL. Anything else, a wrong token or silence closes the socket with 4401."""
    try:
        data = await asyncio.wait_for(ws.receive_json(), WS_AUTH_TIMEOUT_S)
    except (TimeoutError, ValueError, WebSocketDisconnect, RuntimeError):
        return False
    if not isinstance(data, dict) or data.get("kind") != "auth":
        return False
    given = str(data.get("token") or "")
    return bool(given) and secrets.compare_digest(given.encode(), token.encode())


async def _handle_ws_message(
    svc: MuseService,
    ws: WebSocket,
    data: dict[str, Any],
    conn_id: str = "",
    send: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
) -> None:
    kind = data.get("kind") or data.get("type")
    reply = send or ws.send_json  # one writer per socket when the pump shares it
    try:
        if kind == "device":
            # a phone announcing itself: from now on the server may ask it for its screen
            svc.phone.attach(conn_id, data, reply)
            await reply({"kind": "device_ack", "phone": svc.phone_view()})
        elif kind == "device_result":
            if not svc.phone.resolve(data):
                logger.debug("device result for no pending request: {}", data.get("id"))
        elif kind == "send":
            files = data.get("files")
            thread = str(data.get("thread") or MAIN_THREAD)
            text = str(data.get("text", ""))[:20_000]
            attached = [str(f) for f in files][:10] if isinstance(files, list) else None
            language = str(data.get("language") or "")[:20]
            via = str(data.get("via") or "")[:20]
            mid = str(data.get("mid") or "")
            voice = data.get("voice") is True
            seconds = float(s) if isinstance(s := data.get("seconds"), int | float) else 0.0
            reply_to = data.get("reply_to")
            if mid:
                try:
                    sent = svc.send_once(
                        mid, thread, text, attached, language, via, voice, seconds, reply_to
                    )
                except (ValueError, PermissionError) as exc:
                    await reply({"kind": "error", "error": str(exc), "mid": mid})
                    return
                except (sqlite3.Error, OSError):
                    # no receipt: the client asks, or sends the same id again
                    await reply({"kind": "error", "error": "Could not save the message"})
                    return
                await reply({"kind": "sent", "mid": mid, "event": sent["event"]})
                return
            svc.send(
                thread,
                text,
                files=attached,
                language=language,
                via=via,
                voice=voice,
                seconds=seconds,
                reply_to=reply_to,
            )
        elif kind == "approval":
            approval_id = str(data.get("id", ""))
            if approval_id in svc.hub.remote_approvals:
                # nanoMuse: a card raised by another device's run — the answer goes back over the hub
                ok = await svc.hub.decide_remote(
                    approval_id, data.get("approved") is True, reason=str(data.get("reason") or "")
                )
                if not ok:
                    await reply({"kind": "error", "error": "the device did not take the answer"})
                return
            ok = svc.decide(
                approval_id,
                data.get("approved") is True,
                str(data.get("reason", "")),
                user_entered=True,
                on="web",
            )
            if not ok:
                await reply({"kind": "error", "error": "no pending approval with that id"})
        elif kind == "ping":
            await reply({"kind": "pong", "status": svc.ui.overall_status()})
        elif kind == "auth":
            pass  # a client that sends its token first even though the runtime has none
        else:
            await reply({"kind": "error", "error": f"unknown message kind: {kind}"})
    except ConfirmNeeded as exc:
        await reply({"kind": "error", "error": str(exc), "code": exc.code})
    except (ValueError, PermissionError) as exc:
        await reply({"kind": "error", "error": str(exc)})
    except CloudError as exc:
        await reply({"kind": "error", "error": exc.describe(), "code": exc.code})


__all__ = ["STATIC_DIR", "create_app"]
