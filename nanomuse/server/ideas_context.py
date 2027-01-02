"""What the model is told about the person when it writes the ideas.

A fact counts by its kind and by how well it fits what is going on now, and only then by its age:
an old preference that matters stays in, a passing note from yesterday need not."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from nanomuse.logger import logger

if TYPE_CHECKING:
    from nanomuse.calendar import CalendarFeeds
    from nanomuse.memory import Interests, MemoryItem, MemoryStore

#: the categories ``remember`` offers; anything else is a passing note
KINDS = {"profile": 3.0, "preference": 3.0, "project": 2.5, "routine": 2.0, "contact": 1.5}
OTHER = 1.0
MEMORIES = 30
#: however little they fit, the newest ones are in
NEWEST = 4
DAYS = 7


def _age_days(item: MemoryItem, now: datetime) -> float:
    try:
        at = datetime.fromisoformat(item.updated_at or item.created_at)
    except ValueError:
        return 365.0
    at = at if at.tzinfo else at.replace(tzinfo=UTC)
    return max((now - at).total_seconds() / 86400, 0.0)


def choose(
    items: list[MemoryItem], fitting: list[MemoryItem], limit: int, now: datetime
) -> list[MemoryItem]:
    """The ``limit`` memories that say most; ``fitting`` are those found for what is going on,
    best first. Each further one of a kind counts a little less, so none fills the list."""
    rank = {m.id: 1 - n / max(len(fitting), 1) for n, m in enumerate(fitting)}
    newest = sorted(items, key=lambda m: _age_days(m, now))[: min(NEWEST, limit)]
    chosen = {m.id: m for m in newest}

    def worth(m: MemoryItem) -> float:
        fresh = 0.5 ** (_age_days(m, now) / 30)
        return KINDS.get(m.category, OTHER) + 2.5 * rank.get(m.id, 0.0) + fresh

    of_kind: Counter[str] = Counter()
    placed = []
    for m in sorted(items, key=worth, reverse=True):
        placed.append((worth(m) - 0.08 * of_kind[m.category], m))
        of_kind[m.category] += 1
    for _, m in sorted(placed, key=lambda row: row[0], reverse=True):
        if len(chosen) >= limit:
            break
        chosen[m.id] = m
    return list(chosen.values())


async def memories(store: MemoryStore, about: str, limit: int = MEMORIES) -> list[MemoryItem]:
    """Recall by meaning when an embedding endpoint is there, by words when it is not."""
    items = [m for m in store.all(limit=None) if m.category != "interest"]
    if len(items) <= limit:
        return items
    fitting: list[MemoryItem] = []
    if about.strip():
        try:
            fitting = await store.search_async(about, limit=limit)
        except Exception as exc:  # noqa: BLE001 - recall by meaning may be missing
            logger.debug("ideas: recall by meaning is not there: {}", type(exc).__name__)
            fitting = store.search(about, limit=limit)
    return choose(items, fitting, limit, datetime.now(UTC))


def coming_up(calendar: CalendarFeeds, today: date) -> str:
    """The events of the next days, as lines."""
    if not calendar.by_itself():
        return ""
    events = calendar.agenda(today, days=DAYS)[:15]
    return calendar.render(events, today) if events else ""


async def lines(
    store: MemoryStore | None,
    interests: Interests | None,
    calendar: CalendarFeeds,
    goals: list[str],
    posts: list[dict[str, Any]],
) -> list[str]:
    today = datetime.now().astimezone().date()
    agenda = coming_up(calendar, today)
    cares = interests.section() if interests is not None else ""
    out = [f"- today is {today:%A %Y-%m-%d}"] if agenda else []
    if store is not None:
        for m in await memories(store, "\n".join([*goals, agenda, cares])[:4000]):
            out.append(f"- memory ({m.category}): {m.content}")
    if cares:
        out.append("- what they care about, most important first:\n" + cares)
    if agenda:
        out.append("- the calendar of the next days:\n" + agenda)
    liked = [str(p["title"]) for p in posts if p.get("liked")][:12]
    if liked:
        out.append("- Feed posts they liked: " + "; ".join(liked))
    return out


__all__ = ["choose", "lines", "memories"]
