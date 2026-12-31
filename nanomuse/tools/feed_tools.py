"""A post in the person's Feed, written by the agent as it works."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nanomuse.schema import RiskLevel, ToolResult
from nanomuse.tools.base import BaseTool

FEED_AREAS = (
    "planning",
    "research",
    "goals",
    "money",
    "health",
    "home",
    "learning",
    "people",
    "files",
    "fun",
)
#: the area of the personal post of the day, which every device shows as "Your day"
DAY_AREA = "day"


class FeedPost(BaseTool):
    name: str = "feed_post"
    description: str = (
        "Write one post into the user's Feed: a find worth keeping, a digest, something they "
        "asked you to put there. One post per topic, each with its own headline; never a "
        "collection of several finds. It shows on all of their devices without a notification. "
        "Not for ordinary replies."
    )
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "A headline, at most 12 words."},
            "body": {
                "type": "string",
                "description": "40-120 words of Markdown, the source linked inline; no heading.",
            },
            "area": {"type": "string", "enum": list(FEED_AREAS)},
            "follow_up": {
                "type": "boolean",
                "description": "true only for a real development of a story already in the Feed; "
                "say in the first sentence what is new.",
            },
        },
        "required": ["title", "body"],
    }
    risk: RiskLevel = RiskLevel.SAFE
    # the server's Feed; None when a post with this title is already there
    write: Callable[[str, str, str], dict[str, Any] | None]
    # headlines already in the Feed that look like the same story
    similar: Callable[[str, str], list[str]] | None = None

    async def execute(
        self,
        title: str = "",
        body: str = "",
        area: str = "research",
        follow_up: bool = False,
        **_: Any,
    ) -> ToolResult:
        if not title.strip() or not body.strip():
            return ToolResult.fail("`title` and `body` are required")
        same = [] if follow_up or self.similar is None else self.similar(title, body)
        if same:
            return ToolResult.fail(
                "Not posted. The Feed may have this story already: "
                + "; ".join(same)
                + ". Leave it out if it is the same story. If it is a different one, or there is a "
                "real development, call feed_post again with follow_up=true."
            )
        post = self.write(title, body, area)
        if post is None:
            return ToolResult.fail("The Feed already has a post with this title.")
        return ToolResult(output=f"Posted to the Feed: {post['title']}")


__all__ = ["DAY_AREA", "FEED_AREAS", "FeedPost"]
