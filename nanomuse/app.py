"""Composition root: wires settings → stores, vault, Sentinel, tools, LLM, agent."""

from __future__ import annotations

import asyncio
import contextlib
import os
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

from nanomuse import apart, fence, prompts
from nanomuse.agent import MuseAgent
from nanomuse.agent.holds import Holds
from nanomuse.background import spawn
from nanomuse.calendar import CalendarFeeds
from nanomuse.cloud import CLOUD_KEY, DEFAULT_GUI_MODEL, model_url
from nanomuse.computer.link import ComputerLink
from nanomuse.config import (
    CHATGPT_PROVIDER,
    PROTOCOLS,
    SIGN_INS,
    LLMSettings,
    ReviewSettings,
    Settings,
)
from nanomuse.connectors import SignIns
from nanomuse.contacts import ContactBook
from nanomuse.goals import Goal, GoalStore
from nanomuse.goals.contracts import collect_workspace_evidence
from nanomuse.goals.evaluation import Contract, Evidence
from nanomuse.goals.shadow import (
    ShadowGoalObserver,
    is_host_alive,
    register_live_host,
    unregister_live_host,
)
from nanomuse.llm import BaseLLM, catalogue, create_llm, usage_log
from nanomuse.llm.catalogue import Provider
from nanomuse.logger import logger, setup_logging
from nanomuse.memory import Embedder, Interests, MemoryIndex, MemoryStore
from nanomuse.memory.embeddings import embedding_target
from nanomuse.persona_docs import PersonaDocStore
from nanomuse.phone import PhoneLink
from nanomuse.phone.operator import AUTO_LANGUAGE, COMPUTER, PhoneOperator
from nanomuse.phone_events import KEEP_DEFAULT, PhoneEvents
from nanomuse.phone_questions import PhoneQuestions
from nanomuse.reminders import ReminderStore
from nanomuse.runtime import device, device_mcp_server
from nanomuse.sandbox import Sandbox
from nanomuse.search import WebSearchProvider
from nanomuse.sentinel import AuditLog, Sentinel
from nanomuse.sentinel.review import ReviewClient, SentinelReviewer
from nanomuse.skills import SkillLibrary
from nanomuse.skills.optional import settle
from nanomuse.sources import CALENDAR, Sources
from nanomuse.tools import (
    AskUser,
    Browser,
    Calendar,
    Contacts,
    Files,
    Forget,
    Goals,
    InterestTool,
    MCPManager,
    ProfileDoc,
    PythonExecute,
    ReadEmails,
    Recall,
    Remember,
    Reminders,
    SendEmail,
    Shell,
    Skills,
    Terminate,
    ToolCollection,
    Triggers,
    WeatherTool,
    WebFetch,
    WebSearch,
    playwright_available,
)
from nanomuse.tools.browser_captcha import CaptchaTool
from nanomuse.tools.chats_tool import ChatsTool, OneChat
from nanomuse.tools.computer import ComputerAct, ComputerScreen, ComputerTask
from nanomuse.tools.phone import PhoneAct, PhoneScreen, PhoneTask
from nanomuse.triggers import TriggerStore
from nanomuse.ui import UI
from nanomuse.vault import CredentialVault
from nanomuse.weather import PLACE_FILE, LastPlace, Weather


class NanoMuseApp:
    def __init__(
        self,
        settings: Settings,
        ui: UI,
        llm: BaseLLM | None = None,
        session_id: str | None = None,
        phone: PhoneLink | None = None,
    ):
        self.settings = settings
        self.ui = ui
        # The phone, when a server is around to hold its socket (the CLI has none).
        self.phone = phone
        setup_logging(settings.log_level, settings.data_dir / "logs")
        settings.ensure_dirs()
        # before anything is read or a command runs: who may see what (only in the container)
        for problem in apart.prepare(
            settings.data_dir, settings.agent.workspace, settings.skills_dir
        ):
            logger.warning("commands of their own user: {}", problem)
        if said := fence.notice():
            logger.warning("commands and the network: {}", said)
        self.session_id = (
            session_id or datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        )

        self.vault = CredentialVault(settings.vault_file, settings.vault_key_file)
        self.memory = MemoryStore(settings.memory_db) if settings.memory.enabled else None
        self.interests = Interests(self.memory) if self.memory is not None else None
        self.embedder: Embedder | None = None
        self.attach_embedder()
        self.goals = GoalStore(settings.goals_db)
        self.shadow_goals = ShadowGoalObserver(
            settings.goal_shadow_db, enabled=settings.agent.goal_shadow_eval
        )
        self.goal_contract_provider: Callable[[Goal], Contract | None] | None = lambda goal: (
            self.goals.get_contract(goal.id)
        )
        self.goal_evidence_collector: (
            Callable[[Goal, Contract | None, str, int], Sequence[Evidence]] | None
        ) = lambda goal, contract, run_id, attempt: collect_workspace_evidence(
            goal,
            contract,
            run_id,
            attempt,
            workspace=self.settings.agent.workspace,
        )
        self.reminders = ReminderStore(settings.reminders_db)
        self.triggers = TriggerStore(settings.triggers_db)
        #: what the iPhone told by itself (the server says for how long it is kept)
        self.phone_keep: Callable[[], int] = lambda: KEEP_DEFAULT
        self.phone_events = PhoneEvents(
            settings.data_dir / "phone-events.db", keep=lambda: self.phone_keep()
        )
        #: what this server asks the iPhone; the server says how it is told
        self.phone_questions = PhoneQuestions()
        self.calendar = CalendarFeeds(
            settings.connectors.calendar, vault=self.vault, cache_file=settings.calendar_cache
        )
        self.contacts = ContactBook(
            settings.connectors.contacts,
            vault=self.vault,
            own_file=settings.contacts_file,
            cache_file=settings.contacts_cache,
        )
        settle(settings)
        self.skills = SkillLibrary(settings.skills, own_dir=settings.skills_dir)
        usage_log.keep_in(settings.data_dir)
        self.audit = AuditLog(settings.audit_file, session_id=self.session_id)
        self.sentinel = Sentinel(
            settings.sentinel,
            audit=self.audit,
            ui=ui,
            vault=self.vault,
            persistent_approvals_file=settings.data_dir / "approvals.json",
            memory=self.memory,
            links_file=settings.data_dir / "links.db",
        )
        self.sentinel.captcha.enabled = lambda: self.settings.browser.captcha_help
        self.llm = llm or self.make_llm()
        self.reviewer = SentinelReviewer(
            settings=lambda: self.settings.sentinel.review,
            client=self.make_review_llm,
            audit=self.audit,
            redact=self.vault.redact,
            known_secrets=self.review_known_secrets,
        )
        self.sentinel.reviewer = self.reviewer
        # Holds: the person takes the browser, the screen or the phone over for a while and
        # the tools wait (docs/browser.md). The server routes the cards; the CLI has none.
        self.holds = Holds(emit=getattr(ui, "on_hold", None))
        # the relay's hands model for the account (set by the hub from /v1/models' `for`)
        self.cloud_gui_model: str = ""
        # On the phone, the app's own capabilities (clipboard, calendar, alarms …) are an MCP
        # server on 127.0.0.1; it joins the configured ones as `device`.
        self.device = device()
        mcp_servers = list(settings.mcp.servers)
        if self.device is not None and self.device.has_host:
            mcp_servers.append(device_mcp_server(self.device))
        self.sign_ins = SignIns(settings.data_dir, self.vault)
        # a service that wants the person to sign in again; the server says it to them
        self.on_sign_in_ended: Callable[[str], None] = lambda _name: None
        self.mcp = (
            MCPManager(
                mcp_servers,
                resolve=lambda v: self.vault.resolve(v, strict=False),
                redact=self.vault.redact,
                auth=self.sign_ins.auth,
                built_in=self.sign_ins.social.open,
                ask=lambda *question: self.sentinel.service_asks(*question),
                ended=lambda name: self.on_sign_in_ended(name),
            )
            if mcp_servers
            else None
        )
        # This computer's own screen and hands (docs/every-device.md); the link exists when
        # there is a display to look at, the tools only while [hands] is on.
        self.computer: ComputerLink | None = None
        if self.device is None:
            self.computer = ComputerLink(
                settings.hands,
                shots_dir=settings.agent.workspace / "screenshots",
                on_event=getattr(ui, "on_hands", None),
            )
        self.docs = PersonaDocStore(settings.data_dir)
        self.tools = self._build_tools()
        self.sources = Sources(
            settings,
            tools=lambda: self.tools,
            readable=lambda value: bool(
                value and not self.vault.has_placeholders(self.vault.resolve(value, strict=False))
            ),
        )
        self.tools.sources = self.sentinel.sources = self.sources
        self.sources.phone_kept = self.phone_events.counts
        self.sources.people = lambda: len(self.contacts) > 0
        self.calendar.allowed = lambda: self.sources.automatic(CALENDAR)
        self.agent = MuseAgent(
            settings=settings,
            llm=self.llm,
            tools=self.tools,
            sentinel=self.sentinel,
            ui=ui,
            audit=self.audit,
            memory=self.memory,
            goals=self.goals,
            calendar=self.calendar,
            contacts=self.contacts,
            skills=self.skills,
            session_file=settings.data_dir / "sessions" / f"{self.session_id}.json",
        )

    def attach_embedder(self) -> None:
        """(Re)build the embedding client from the current settings and give the memory
        store its index — at start, and again when the model or the embeddings endpoint is
        changed in the app. Vectors already stored are kept per model, so a switch back is
        free."""
        old = self.embedder
        self.embedder = None
        if self.memory is not None and self.settings.memory.embeddings != "off":
            self.embedder = Embedder(
                self.settings.memory, self.settings.llm, api_key=self._embedding_key()
            )
        if self.memory is not None:
            self.memory.index = (
                MemoryIndex(self.memory, self.embedder) if self.embedder is not None else None
            )
        if old is not None:
            with contextlib.suppress(RuntimeError):
                spawn(old.close(), "closing the previous embedder")

    def _embedding_key(self) -> str:
        """The key that belongs to the embeddings address (:func:`embedding_target`), resolved
        from the vault when it refers there."""
        key = embedding_target(self.settings.memory, self.settings.llm)[1]
        if self.vault.has_placeholders(key):
            key = self.vault.resolve(key, strict=False)
            if self.vault.has_placeholders(key):
                key = ""
        return key

    # ------------------------------------------------------------------ llm
    def make_llm(self, llm_settings: LLMSettings | None = None) -> BaseLLM:
        """The model client. ``llm.api_key`` may be a ``{{vault:NAME}}`` reference (that is
        how a key entered in the app is stored); it is resolved here, for the HTTP client
        only — the model itself never sees it."""
        llm_settings = llm_settings or self.settings.llm
        if self.vault.has_placeholders(llm_settings.api_key):
            key = self.vault.resolve(llm_settings.api_key, strict=False)
            if self.vault.has_placeholders(key):
                logger.warning("llm.api_key refers to a vault secret that is not set: {}", key)
                key = ""
            llm_settings = llm_settings.model_copy(update={"api_key": key})
        return create_llm(llm_settings, data_dir=self.settings.data_dir)

    def llm_is_cloud(self) -> bool:
        """Whether the chat model is the account: the relay as the endpoint, or the Cloud
        key from the vault."""
        llm = self.settings.llm
        if CLOUD_KEY in str(llm.api_key or ""):
            return True
        base = str(llm.base_url or "").rstrip("/")
        return bool(base) and base == model_url(self.settings.cloud.base_url).rstrip("/")

    def review_llm_settings(
        self, review: ReviewSettings | None = None, execution_llm: BaseLLM | None = None
    ) -> LLMSettings:
        """Derive the review slot without resolving credentials into plaintext.

        A changed provider or endpoint never inherits the execution slot's key, headers,
        request body, or proxy. An explicit model alone stays on that slot's endpoint.
        """
        review = review or self.settings.sentinel.review
        current = execution_llm or self.llm
        while isinstance(inner := getattr(current, "inner", None), BaseLLM):
            current = inner
        active = getattr(current, "settings", None)
        if not isinstance(active, LLMSettings):
            active = self.settings.llm
        provider = review.provider or active.provider
        base_url: str | None = review.base_url
        if not base_url:
            base_url = review.endpoint if provider != active.provider else active.endpoint
        same_endpoint = provider == active.provider and (base_url or "").rstrip("/") == (
            active.endpoint or ""
        ).rstrip("/")
        return LLMSettings(
            provider=provider,
            model=review.model or active.model or str(getattr(current, "model", "") or ""),
            base_url=base_url,
            api_key=review.api_key or (active.api_key if same_endpoint else ""),
            extra_headers=dict(active.extra_headers) if same_endpoint else {},
            extra_body=dict(active.extra_body) if same_endpoint else {},
            proxy=active.proxy if same_endpoint else "",
            tool_mode="native",
            vision="off",
            stream=False,
            temperature=0.0,
            max_tokens=review.max_output_tokens,
            max_retries=0,
            timeout=review.timeout,
        )

    def make_review_llm(
        self, review: ReviewSettings, execution_llm: BaseLLM | None = None
    ) -> ReviewClient:
        """Use the actual turn's model by default, with an independent message list."""
        settings = self.review_llm_settings(review, execution_llm)
        if not review.configured and not review.api_key:
            return ReviewClient(
                execution_llm or self.llm, settings.provider, settings.model, owned=False
            )
        if self.vault.has_placeholders(settings.api_key):
            key = self.vault.resolve(settings.api_key, strict=False)
            if self.vault.has_placeholders(key):
                key = ""
            settings = settings.model_copy(update={"api_key": key})
        return ReviewClient(
            create_llm(settings, data_dir=self.settings.data_dir),
            settings.provider,
            settings.model,
            owned=True,
        )

    def review_known_secrets(self, execution_llm: BaseLLM | None = None) -> list[str]:
        """Known plaintext client credentials also need masking outside named secret fields."""
        values = [self.settings.llm.api_key, self.settings.sentinel.review.api_key]
        values.extend(self.settings.llm.extra_headers.values())
        for client in (self.llm, execution_llm):
            if client is None:
                continue
            while isinstance(inner := getattr(client, "inner", None), BaseLLM):
                client = inner
            config = getattr(client, "settings", None)
            if isinstance(config, LLMSettings):
                values.append(config.api_key)
                values.extend(config.extra_headers.values())
        # Vault values are handled by vault.redact; preserve unresolved placeholders as
        # placeholders. None of these values enters the prompt or observation log.
        return [value for value in values if value and not self.vault.has_placeholders(value)]

    def cloud_signed_in(self) -> bool:
        """Whether the account is signed in on this runtime (the Cloud key is in the vault),
        whichever provider the chat model is."""
        return bool(self.vault.get(CLOUD_KEY))

    def cloud_models_on(self) -> bool:
        """Whether the account's models are a source: signed in and ``[cloud] models`` not
        switched off (the apps' *Use Puck Server models*). Every automatic rung that
        would reach the relay (the hands, pictures, clips, the providers' listing) asks
        this, not :meth:`cloud_signed_in`; the sign-in is a different question."""
        return self.cloud_signed_in() and self.settings.cloud.models

    def chat_entry(self) -> Provider | None:
        """The catalogue entry the chat model is on: the one ``[llm] provider`` names, else
        the one whose host ``base_url`` is. None for the relay, the ChatGPT sign-in and a
        host the catalogue does not list (a local server, a gateway)."""
        llm = self.settings.llm
        if self.llm_is_cloud() or llm.provider == CHATGPT_PROVIDER:
            return None
        cat = catalogue.load()
        if llm.provider not in PROTOCOLS:
            return cat.get(llm.provider)
        return cat.by_base_url(llm.base_url)

    def hands_choice(self, default_only: bool = False) -> tuple[str, str]:
        """Where the hands' model comes from and which it is, in the order of the Models
        contract (§3): ``("gui", m)`` for an explicit ``[gui] model``; else ``("chat", m)``
        — the chat provider's own hands model when it is an own provider with vision, the
        chat model itself on a host the catalogue does not know; else ``("cloud", m)`` —
        the relay's hands model when the account is signed in and its models are on; else
        the chat model. ``default_only`` answers what it would be without ``[gui]``."""
        gui, llm = self.settings.gui, self.settings.llm
        if gui.model and not default_only:
            return "gui", gui.model
        cloud_model = self.cloud_gui_model or DEFAULT_GUI_MODEL
        if self.llm_is_cloud():
            return "cloud", cloud_model
        entry = self.chat_entry()
        if entry is None or entry.has("vision"):
            # an own provider with vision: its hands model; the ChatGPT sign-in reads
            # pictures; a host the catalogue does not list is whatever the person installed
            return "chat", (entry.defaults.get("hands") if entry else "") or llm.model
        if self.cloud_models_on():
            # a chat provider that cannot see, and an account that can (while its models are on)
            return "cloud", cloud_model
        return "chat", llm.model

    def gui_model(self, default_only: bool = False) -> str:
        """The model the hands use (contract C4): ``[gui] model`` when set; else what
        :meth:`hands_choice` resolves. ``default_only`` answers what it would be without
        ``[gui]``."""
        return self.hands_choice(default_only)[1]

    def make_gui_llm(self) -> BaseLLM:
        """The model for the GUI operator: ``[gui]`` where set, the main model's settings
        for the rest — so one provider and one key can serve both. Without a ``[gui]``
        model the hands follow :meth:`hands_choice`: the relay's hands model under the
        account key when that is the answer, even while the chat model is elsewhere."""
        gui, llm = self.settings.gui, self.settings.llm
        where, model = self.hands_choice()
        if where == "cloud" and not self.llm_is_cloud():
            merged = LLMSettings(
                provider="openai",
                model=model,
                base_url=model_url(self.settings.cloud.base_url),
                api_key=self.vault.get(CLOUD_KEY) or "",
                tool_mode="native",
                stream=False,
                temperature=0.0,
                max_tokens=llm.max_tokens,
                timeout=llm.timeout,
            )
            return create_llm(merged, data_dir=self.settings.data_dir)
        # `[gui] provider` may be a catalogue id, which brings its own endpoint
        gui_base = gui.endpoint
        provider = gui.provider if gui.model else llm.provider
        if not gui_base and provider not in SIGN_INS:
            # no address of its own: the chat model's, with the provider that address belongs
            # to (a sign-in has none, and its slot must not fall back to OpenAI's)
            gui_base = llm.endpoint
            if not gui_base:
                provider = llm.provider
        own_host = provider in SIGN_INS or (bool(gui_base) and gui_base != llm.endpoint)
        key = gui.api_key or (llm.api_key if not own_host else "")
        if self.vault.has_placeholders(key):
            key = self.vault.resolve(key, strict=False)
            if self.vault.has_placeholders(key):
                logger.warning("gui.api_key refers to a vault secret that is not set: {}", key)
                key = ""
        merged = LLMSettings(
            provider=provider,
            model=model,
            base_url=None if provider in SIGN_INS else gui_base,
            api_key=key,
            tool_mode="native",
            stream=False,
            # grounding wants the model's first choice, not a sample
            temperature=0.0,
            max_tokens=llm.max_tokens,
            timeout=llm.timeout,
            extra_headers=dict(llm.extra_headers) if not own_host else {},
            # the same host is reached the same way: through the chat model's proxy
            proxy=llm.proxy if not own_host else "",
        )
        return create_llm(merged, data_dir=self.settings.data_dir)

    # ------------------------------------------------------------------ tools
    def _build_tools(self) -> ToolCollection:
        s = self.settings
        ws: Path = s.agent.workspace
        self.sandbox = Sandbox(
            s.sandbox,
            workspace=ws,
            extra_roots=list(s.agent.extra_roots),
            data_dir=s.data_dir,
            # a skill's scripts and references are readable from inside the box
            ro_roots=[self.skills.own_dir, self.skills.builtin_dir] if s.skills.enabled else [],
            # and so are the tools the user shares with it (a CLI under ~/.nvm; its login)
            shared=list(s.sandbox.share),
            shared_ro=list(s.sandbox.share_read_only),
        )
        tools = ToolCollection(
            Terminate(),
            AskUser(ui=self.ui),
            Files(workspace=ws, extra_roots=list(s.agent.extra_roots)),
            Shell(workspace=ws, sandbox=self.sandbox),
            PythonExecute(workspace=ws, sandbox=self.sandbox),
            WebSearch(provider=WebSearchProvider(s.connectors.search, vault=self.vault)),
            WebFetch(),
            Goals(store=self.goals),
            Reminders(store=self.reminders),
            Triggers(store=self.triggers, available=self.trigger_kinds),
        )
        tools.add(ChatsTool(chats=OneChat(lambda: self.agent.messages), here=lambda _id: True))
        if s.connectors.weather.enabled:
            tools.add(
                WeatherTool(
                    weather=Weather(s.connectors.weather),
                    last=LastPlace(s.data_dir / PLACE_FILE),
                    locale=lambda: (s.agent.language, ""),
                )
            )
        if self.memory is not None:
            tools.add(
                Remember(store=self.memory, docs=self.docs),
                Recall(store=self.memory),
                Forget(store=self.memory, docs=self.docs),
                InterestTool(book=Interests(self.memory), docs=self.docs),
                ProfileDoc(docs=self.docs),
            )
        if s.connectors.email.mailboxes():
            tools.add(
                ReadEmails(settings=s.connectors.email, vault=self.vault),
                SendEmail(settings=s.connectors.email, vault=self.vault, book=self.contacts),
            )
        if s.connectors.calendar.enabled:
            tools.add(Calendar(feeds=self.calendar, workspace=ws))
        if s.connectors.contacts.enabled:
            tools.add(Contacts(book=self.contacts))
        if s.skills.enabled:
            tools.add(Skills(library=self.skills))
        if s.gui.enabled and self.phone is not None:
            tools.add(*self.phone_tools())
        if s.hands.enabled and self.computer is not None:
            tools.add(*self.computer_tools())
        if s.browser.enabled:
            browser = self.browser_tool()
            tools.add(browser)
            if s.browser.captcha_help:
                tools.add(self.captcha_tool(browser))
        return tools

    def captcha_tool(self, browser: Browser) -> CaptchaTool:
        """Help with a captcha, on the person's own word (nanomuse/sentinel/captcha.py)."""
        return CaptchaTool(
            browser=browser,
            rules=self.sentinel.captcha,
            vision=lambda: self.settings.llm.vision != "off",
        )

    def browser_tool(self) -> Browser:
        """The browser: Playwright here, or the phone's WebView through the phone link."""
        s = self.settings
        tool = Browser(
            headless=s.browser.headless,
            timeout_ms=s.browser.timeout_ms,
            workspace=s.agent.workspace,
            backend_mode=s.browser.backend,
            default_profile=s.browser.profile,
            link=self.phone,
            holds=self.holds,
        )
        if not playwright_available() and s.browser.backend != "device" and self.device is None:
            logger.warning(
                "browser.enabled=true but playwright is missing: pip install 'nanomuse[browser]' "
                "(the browser tool will use the phone's WebView when the app is connected)"
            )
        return tool

    def phone_tools(self) -> list[PhoneScreen | PhoneAct | PhoneTask]:
        """The three phone tools, sharing one link and one operator."""
        assert self.phone is not None
        gui = self.settings.gui
        act = PhoneAct(
            link=self.phone,
            gui=gui,
            holds=self.holds,
        )

        def language() -> str:
            lang = self.settings.agent.language
            return AUTO_LANGUAGE if lang in ("", "auto") else lang

        operator = PhoneOperator(
            self.phone,
            gui,
            self.sentinel,
            act,
            self.ui,
            make_llm=self.make_gui_llm,
            language=language,
            traces_dir=self.settings.data_dir / "phone-traces",
            holds=self.holds,
        )
        self.phone_operator = operator
        return [
            PhoneScreen(link=self.phone, holds=self.holds),
            act,
            PhoneTask(link=self.phone, operator=operator, holds=self.holds),
        ]

    def computer_tools(self) -> list[ComputerScreen | ComputerAct | ComputerTask]:
        """The three tools for this computer's screen, sharing one link and one operator
        (the phone's operator loop, speaking the `computer_use` dialect)."""
        assert self.computer is not None
        gui = self.settings.gui

        async def app_gate(app_id: str, label: str) -> bool:
            # "Let <Muse> use <App>?" — the agent's name as the person set it
            muse = str(self.settings.agent.name or "Puck")
            return await self.sentinel.allow_app(app_id, label, muse)

        act = ComputerAct(
            link=self.computer,
            gui=gui,
            holds=self.holds,
            app_gate=app_gate,
        )

        def language() -> str:
            lang = self.settings.agent.language
            return AUTO_LANGUAGE if lang in ("", "auto") else lang

        operator = PhoneOperator(
            self.computer,  # type: ignore[arg-type]  # the same face as the phone link
            gui,
            self.sentinel,
            act,
            self.ui,
            make_llm=self.make_gui_llm,
            language=language,
            traces_dir=self.settings.data_dir / "computer-traces",
            dialect=COMPUTER,
            holds=self.holds,
        )
        self.computer_operator = operator
        return [
            ComputerScreen(link=self.computer, holds=self.holds),
            act,
            ComputerTask(link=self.computer, operator=operator, holds=self.holds),
        ]

    def set_hands_enabled(self, enabled: bool) -> None:
        """Turn this computer's screen tools on or off while running (the switch in the app)."""
        self.settings.hands.enabled = bool(enabled)
        if self.computer is None:
            return
        present = "computer_act" in self.tools
        if enabled and not present:
            self.tools.add(*self.computer_tools())
        elif not enabled and present:
            for name in ("computer_screen", "computer_act", "computer_task"):
                self.tools.remove(name)

    def set_gui_enabled(self, enabled: bool) -> None:
        """Turn the phone tools on or off while running (the switch in the app)."""
        self.settings.gui.enabled = bool(enabled)
        if self.phone is None:
            return
        present = "phone_act" in self.tools
        if enabled and not present:
            self.tools.add(*self.phone_tools())
        elif not enabled and present:
            for name in ("phone_screen", "phone_act", "phone_task"):
                self.tools.remove(name)

    def trigger_kinds(self) -> dict[str, bool]:
        """Which trigger kinds have their connector: mail needs the mailbox, event the
        calendar, phone an iPhone that is signed in, watch any of them, device a Cloud account with this computer joining the hub."""
        s = self.settings
        mail = bool(s.connectors.email.mailboxes())
        calendar = bool(s.connectors.calendar.enabled and s.connectors.calendar.feeds)
        return {
            "mail": mail,
            "event": calendar,
            "watch": mail or calendar or self.sources.phone(),
            **dict.fromkeys(("phone", "arrive", "leave"), self.sources.phone()),
            "hook": True,
            "device": bool(s.hub.enabled and self.cloud_signed_in()),
        }

    async def start(self) -> NanoMuseApp:
        """Connect optional MCP servers. Call once before using the agent."""
        if self.mcp is not None:
            for tool in await self.mcp.connect():
                self.tools.add(tool)
        return self

    async def close(self) -> None:
        await self.reviewer.close()
        await self.tools.cleanup()
        if self.mcp is not None:
            await self.mcp.close()
        await self.llm.close()
        if self.embedder is not None:
            await self.embedder.close()
        if self.memory is not None:
            self.memory.close()
        self.goals.close()
        self.shadow_goals.close()
        self.reminders.close()
        self.triggers.close()
        self.phone_events.close()
        self.sentinel.links.close()

    async def __aenter__(self) -> NanoMuseApp:
        return await self.start()

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    def resolve_goal_contract(self, goal: Goal) -> Contract | None:
        if self.goal_contract_provider is None:
            return None
        try:
            contract = self.goal_contract_provider(goal)
            if contract is not None and contract.goal_id != goal.id:
                raise ValueError(f"contract goal_id {contract.goal_id!r} != {goal.id!r}")
            return contract
        except Exception as exc:  # noqa: BLE001 - shadow contract failure must stay isolated
            logger.warning("goal contract provider failed for {}: {}", goal.id, exc)
            return None

    def collect_goal_evidence(
        self, goal: Goal, contract: Contract | None, run_id: str, attempt: int
    ) -> list[Evidence]:
        if self.goal_evidence_collector is None:
            return []
        try:
            return list(self.goal_evidence_collector(goal, contract, run_id, attempt))
        except Exception as exc:  # noqa: BLE001 - shadow evidence failure must stay isolated
            logger.warning("goal evidence collector failed for {}: {}", goal.id, exc)
            return []

    async def collect_goal_evidence_async(
        self, goal: Goal, contract: Contract | None, run_id: str, attempt: int
    ) -> list[Evidence]:
        """Collect goal evidence off the event loop thread for async callers."""
        if self.goal_evidence_collector is None:
            return []
        return await asyncio.to_thread(self.collect_goal_evidence, goal, contract, run_id, attempt)

    # ------------------------------------------------------------------ high-level ops
    async def run(self, task: str) -> str:
        return await self.agent.run(task)

    async def advance_goal(self, goal_id: str, *, source: str = "cli_run") -> str:
        goal = self.goals.get(goal_id)
        if goal is None:
            raise ValueError(f"no goal {goal_id}")
        if goal.status != "active":
            raise ValueError(f"goal {goal_id} is {goal.status}")
        run_id = f"{source}:{uuid.uuid4().hex}"
        attempt = 1
        host_id = f"cli:{os.getpid()}:{run_id}"
        shadow_active = False
        contract: Contract | None = None
        if self.shadow_goals.enabled:
            self.shadow_goals.recover_stale_runs(is_host_alive=is_host_alive)
            register_live_host(host_id)
            contract = self.resolve_goal_contract(goal)
            rec = self.shadow_goals.begin_run(
                run_id,
                goal_id=goal.id,
                source=source,
                attempt=attempt,
                host_id=host_id,
                contract=contract,
                goal_store_status=goal.status,
            )
            shadow_active = rec is not None and rec.created and rec.host_id == host_id
        outcome: str = "failed"
        stop_reason = "error"
        evidence: list[Evidence] = []
        try:
            self.agent.reset()
            surfacing = prompts.SURFACING.get("default", "")
            reply = await self.agent.run(
                prompts.ADVANCE_GOAL_PROMPT.format(goal=goal.render(), surfacing=surfacing),
                run="goal",
            )
            budget_stopped = str(self.agent.last_budget.get("stopped") or "")
            if budget_stopped:
                outcome = "failed"
                stop_reason = f"budget:{budget_stopped}"
            elif self.agent.last_stop_reason in ("step_limit", "terminate_failure", "empty_reply"):
                outcome = "failed"
                stop_reason = self.agent.last_stop_reason
            else:
                outcome = "completed"
                stop_reason = self.agent.last_stop_reason or "normal"
            if shadow_active:
                evidence = await self.collect_goal_evidence_async(goal, contract, run_id, attempt)
            return reply
        except asyncio.CancelledError:
            outcome = "interrupted"
            stop_reason = "cli_interrupt"
            evidence = []
            raise
        except Exception as exc:
            outcome = "failed"
            stop_reason = type(exc).__name__
            if shadow_active:
                try:
                    evidence = await self.collect_goal_evidence_async(
                        goal, contract, run_id, attempt
                    )
                except asyncio.CancelledError:
                    outcome = "interrupted"
                    stop_reason = "cli_interrupt"
                    evidence = []
                    raise
            raise
        finally:
            try:
                if shadow_active:
                    try:
                        latest = self.goals.get(goal.id)
                        store_status = latest.status if latest is not None else goal.status
                    except Exception as exc:  # noqa: BLE001
                        self.shadow_goals.note_external_loss(exc)
                        store_status = ""
                    self.shadow_goals.finish_run(
                        run_id,
                        attempt,
                        state=outcome,
                        stop_reason=stop_reason,
                        evidence=evidence,
                        key_calls=self.agent.last_turn_calls,
                        goal_store_status=store_status,
                    )
            finally:
                if self.shadow_goals.enabled:
                    unregister_live_host(host_id)


__all__ = ["NanoMuseApp"]
