"""Memory tools: remember / recall / forget."""

from __future__ import annotations

from typing import Any

from nanomuse.memory import Interests, MemoryStore
from nanomuse.memory.interests import LEVELS, WEIGHTS, interest_lines
from nanomuse.persona_docs import DOC_NAMES, PersonaDocStore
from nanomuse.schema import RiskLevel, ToolResult
from nanomuse.tools.base import BaseTool, CallAssessment, int_arg


def _short(value: Any, limit: int = 80) -> str:
    text = str(value or "").strip().replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


class Remember(BaseTool):
    name: str = "remember"
    description: str = (
        "Save a durable fact about the user or their preferences for future sessions "
        "(e.g. 'prefers window seats', 'partner is vegetarian', 'works at Acme, timezone UTC+8'). "
        "Keep it short and factual. When a fact has changed (they moved, changed jobs), pass "
        "`replaces` with the id of the memory it supersedes instead of adding a second one. "
        "Never store passwords or payment details here."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "content": {"type": "string"},
            "category": {
                "type": "string",
                "description": "profile | preference | contact | project | routine | other",
            },
            "replaces": {
                "type": "string",
                "description": "id (m_xxxxxxxx) of an existing memory this one updates",
            },
        },
        "required": ["content"],
    }
    risk: RiskLevel = RiskLevel.SAFE
    store: MemoryStore
    # MEMORY.md, the memory all devices of the account share; None keeps facts here only
    docs: PersonaDocStore | None = None

    def _share(self, add: str, drop: str = "") -> None:
        if self.docs is not None:
            self.docs.note_memory(add, drop=[drop])

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        a = super().assess(args)
        # what is remembered stays and shapes every later turn: a change, not a read
        a.risk = RiskLevel.MODERATE
        verb = "update memory" if args.get("replaces") else "remember"
        a.summary = f"{verb}: {_short(args.get('content'))}"
        return a

    async def execute(
        self, content: str = "", category: str = "general", replaces: str = "", **_: Any
    ) -> ToolResult:
        try:
            if replaces:
                old = self.store.get(replaces)
                if old is None:
                    return ToolResult.fail(f"no memory with id {replaces}")
                change = self.store.replace(
                    [replaces], content, category=category or old.category, action="rewrite"
                )
                if change is None or change.after is None:
                    return ToolResult.fail("memory content is empty")
                self._share(change.after.content, old.content)
                return ToolResult(
                    output=f"Updated {replaces} → {change.after.id}: {change.after.content}"
                )
            # The same fact in other words: update that line rather than keep two.
            for _score, twin in self.store.similar(content, threshold=0.8, limit=1):
                if twin.content.strip() == content.strip():
                    break  # an exact repeat: add() hands back the existing line
                change = self.store.replace(
                    [twin.id], content, category=category or twin.category, action="rewrite"
                )
                if change is not None and change.after is not None:
                    self._share(change.after.content, twin.content)
                    return ToolResult(
                        output=f"Updated {twin.id} → {change.after.id}: {change.after.content} "
                        f"(was: {twin.content})"
                    )
            item = self.store.add(content, category=category or "general")
            self._share(item.content)
        except ValueError as exc:
            return ToolResult.fail(str(exc))
        note = ""
        similar = [
            (s, m)
            for s, m in self.store.similar(content, threshold=0.4, limit=2)
            if m.id != item.id
        ]
        if similar:
            note = (
                " Similar memories: "
                + "; ".join(f"[{m.id}] {m.content}" for _, m in similar)
                + "; if this replaces one of them, call remember again with replaces=<id>."
            )
        return ToolResult(output=f"Remembered {item.id}: {item.content}.{note}")


class Recall(BaseTool):
    name: str = "recall"
    description: str = "Search long-term memory for facts about the user relevant to `query`."
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
        "required": ["query"],
    }
    risk: RiskLevel = RiskLevel.SAFE
    reads_private_data: bool = True
    store: MemoryStore

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        a = super().assess(args)
        a.summary = f"recall: {_short(args.get('query'))}"
        return a

    async def execute(self, query: str = "", limit: int = 10, **_: Any) -> ToolResult:
        items = await self.store.search_async(query, limit=int_arg(limit, 10, 1, 50))
        if not items:
            return ToolResult(output="No matching memories.")
        return ToolResult(output="\n".join(i.render() for i in items))


class Forget(BaseTool):
    name: str = "forget"
    description: str = (
        "Delete memories. Provide `memory_id` (e.g. m_1a2b3c4d) to delete one, or `query` to delete "
        "every memory containing that text. Use when the user asks you to forget something."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {"memory_id": {"type": "string"}, "query": {"type": "string"}},
    }
    risk: RiskLevel = RiskLevel.MODERATE
    store: MemoryStore
    docs: PersonaDocStore | None = None

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        a = super().assess(args)
        target = args.get("memory_id") or args.get("query") or "?"
        a.summary = f"forget: {_short(target)}"
        return a

    async def execute(
        self, memory_id: str | None = None, query: str | None = None, **_: Any
    ) -> ToolResult:
        # Name what was forgotten: the result is what the person sees in the chat,
        # and the deletion is in the memory changes, where it can be undone.
        if memory_id:
            item = self.store.get(memory_id)
            if item is None:
                return ToolResult(output=f"No memory with id {memory_id}.")
            self.store.forget(memory_id)
            if self.docs is not None:
                line, others = interest_lines(item.content)
                self.docs.note_memory(drop=[line, *others])
            return ToolResult(
                output=(
                    f"Forgot {item.id}: {item.content}. "
                    "The deletion is in the memory changes and can be undone."
                )
            )
        if query:
            items = self.store.matching(query)
            shared = False
            if self.docs is not None:
                before = self.docs.read("memory")
                self.docs.note_memory(matching=query)
                shared = self.docs.read("memory") != before
            if not items and shared:
                return ToolResult(
                    output=f"Removed what matched '{query}' from the shared MEMORY.md."
                )
            if not items:
                return ToolResult(output=f"No memories matched '{query}'.")
            self.store.forget_matching(query)
            lines = "\n".join(i.render() for i in items)
            return ToolResult(
                output=(
                    f"Forgot {len(items)} memor{'y' if len(items) == 1 else 'ies'} "
                    f"matching '{query}':\n{lines}\n"
                    "The deletion is in the memory changes and can be undone."
                )
            )
        return ToolResult.fail("provide memory_id or query")


class ProfileDoc(BaseTool):
    name: str = "profile_doc"
    description: str = (
        "Read or update one of your living Markdown documents: `soul` (SOUL.md: your voice and "
        "habits), `user` (USER.md: durable user profile and preferences), `memory` (MEMORY.md: "
        "curated project/decision notes), `identity` (IDENTITY.md), or `agents` (AGENTS.md: "
        "workflow rules). Put each fact in ONE store only, never store secrets, and tell the user "
        "in one short line when updating."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["read", "update"]},
            "doc": {"type": "string", "enum": list(DOC_NAMES)},
            "content": {"type": "string"},
            "mode": {"type": "string", "enum": ["append", "replace"]},
        },
        "required": ["action", "doc"],
    }
    risk: RiskLevel = RiskLevel.MODERATE
    docs: PersonaDocStore

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        action = str(args.get("action") or "read")
        doc = str(args.get("doc") or "?")
        if action == "read":
            return CallAssessment(
                risk=RiskLevel.SAFE,
                summary=f"read {doc.upper()}.md",
            )
        a = super().assess(args)
        a.summary = f"update {doc.upper()}.md"
        return a

    async def execute(
        self,
        action: str = "read",
        doc: str = "user",
        content: str = "",
        mode: str = "append",
        **_: Any,
    ) -> ToolResult:
        try:
            if action == "read":
                text = self.docs.read(doc)
                if not text.strip():
                    return ToolResult(output=f"{doc.upper()}.md is currently empty.")
                return ToolResult(output=text)
            if action == "update":
                if not content.strip():
                    return ToolResult.fail("content is required for action='update'")
                saved = self.docs.write(
                    doc, content, mode="replace" if mode == "replace" else "append"
                )
                return ToolResult(
                    output=f"Updated {saved.name.upper()}.md ({len(saved.content)} chars)."
                )
            return ToolResult.fail(f"unknown action: {action}")
        except ValueError as exc:
            return ToolResult.fail(str(exc))


class InterestTool(BaseTool):
    name: str = "interests"
    description: str = (
        "What the user cares about, ranked, with the evidence for it. action=list shows it. "
        "action=note records evidence for a lasting interest (`topic`, concrete; `kind`: said, "
        "asked, used, liked or disliked; `why`: a few words on what they did), for instance when "
        "their listening history or library shows one. Not for errands or one-off questions, and "
        "never for health, religion, politics, money or other people. action=level sets how "
        "important one is (`id`, `level` 1 not interested to 5 very important, 0 automatic), only "
        "when the user said so. To delete one, use `forget` with its id."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["list", "note", "level"]},
            "topic": {"type": "string"},
            "kind": {"type": "string", "enum": list(WEIGHTS)},
            "why": {"type": "string"},
            "id": {"type": "string"},
            "level": {"type": "integer"},
        },
        "required": ["action"],
    }
    risk: RiskLevel = RiskLevel.SAFE
    reads_private_data: bool = True
    book: Interests
    docs: PersonaDocStore | None = None

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        a = super().assess(args)
        action = str(args.get("action") or "list")
        if action != "list":
            a.risk = RiskLevel.MODERATE
        a.summary = f"interests {action}: {_short(args.get('topic') or args.get('id'))}".rstrip(
            ": "
        )
        return a

    async def execute(
        self,
        action: str = "list",
        topic: str = "",
        kind: str = "asked",
        why: str = "",
        id: str = "",  # noqa: A002 - the name the model sees
        level: int = 0,
        **_: Any,
    ) -> ToolResult:
        try:
            if action == "note":
                view = self.book.note(topic, kind or "asked", why)
                if self.docs is not None:
                    self.docs.note_memory(*interest_lines(view.item.content, view.level))
                return ToolResult(output=f"Noted: {view.render()}")
            if action == "level":
                changed = self.book.set_level(id, int_arg(level, 0, 0, 5) or None)
                if changed is None:
                    return ToolResult.fail(f"no interest with id {id}")
                if self.docs is not None:
                    self.docs.note_memory(*interest_lines(changed.item.content, changed.level))
                return ToolResult(output=f"Set: {changed.render()}")
        except ValueError as exc:
            return ToolResult.fail(str(exc))
        ranked = self.book.ranked()
        if not ranked:
            return ToolResult(output="No interests known yet.")
        lines = []
        for i in ranked:
            seen = "; ".join(f"{s.at[:10]} {s.kind}: {s.note}" for s in i.signals[:2])
            word = LEVELS[i.level] + (", set by the user" if i.chosen else "")
            lines.append(f"[{i.item.id}] {i.item.content}, {word}" + (f" ({seen})" if seen else ""))
        return ToolResult(output="\n".join(lines))


__all__ = ["Forget", "InterestTool", "ProfileDoc", "Recall", "Remember"]
