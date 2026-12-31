"""Sentinel policy engine – decides *allow / ask / deny* for a tool call.

1. ``deny_tools``: never.
2. The first matching ``[[sentinel.rules]]`` (tool glob + argument globs).
3. ``always_allow_tools`` / ``always_ask_tools``.
4. The level × the kind of step (:mod:`nanomuse.permissions`).
5. The kinds that are asked about every time (sending, buying, deleting for good) stay a
   question whatever 3 and 4 said; only an explicit ``allow`` rule answers them.
6. Taint tracking: once private data has been read, a step that can carry it to a destination
   the owner did not set is a question at every level, and reading a web page nobody named is
   refused without one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from fnmatch import fnmatch
from typing import Any

from nanomuse.config import SentinelSettings
from nanomuse.permissions import EACH_TIME, MODES, Kind, Level, asks
from nanomuse.tools.base import CallAssessment


class Decision(str, Enum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


@dataclass
class PolicyResult:
    decision: Decision
    reasons: list[str] = field(default_factory=list)
    #: what the question is about, and what a yes covers for the rest of the task
    kind: Kind = Kind.CHANGE
    #: a yes counts for this call alone
    once: bool = False
    #: for :attr:`Kind.SHARE`: the place a yes is for
    place: str = ""
    #: reading a page the conversation never saw, after private data: refused, not asked
    unknown_page: bool = False


def _match_any(name: str, patterns: list[str]) -> bool:
    return any(fnmatch(name, p) for p in patterns)


def host_allowed(host: str | None, allowlist: list[str]) -> bool:
    if not host:
        return False
    host = host.lower().rstrip(".")
    for pattern in allowlist:
        pattern = pattern.lower()
        if pattern == "*" or fnmatch(host, pattern):
            return True
        # "example.com" should also cover "www.example.com"
        if not pattern.startswith("*") and host.endswith("." + pattern):
            return True
    return False


class Policy:
    def __init__(self, settings: SentinelSettings):
        self.settings = settings

    def _rule_matches(
        self, rule_tool: str, match: dict[str, str], tool: str, args: dict[str, Any]
    ) -> bool:
        if not fnmatch(tool, rule_tool):
            return False
        for key, pattern in match.items():
            value = args.get(key, "")
            if isinstance(value, (dict, list)):
                value = str(value)
            if not fnmatch(str(value), pattern):
                return False
        return True

    def evaluate(
        self,
        tool: str,
        args: dict[str, Any],
        assessment: CallAssessment,
        tainted: bool = False,
        address_seen: bool = False,
        clean: bool = True,
    ) -> PolicyResult:
        s = self.settings
        kind = assessment.step()
        result = PolicyResult(Decision.ALLOW, kind=kind, once=kind in EACH_TIME)

        if _match_any(tool, s.deny_tools):
            result.decision = Decision.DENY
            result.reasons = [f"'{tool}' is in sentinel.deny_tools"]
            return result

        by_rule = False
        for rule in s.rules:
            if self._rule_matches(rule.tool, rule.match, tool, args):
                result.reasons = [
                    rule.reason or f"matched rule tool='{rule.tool}' match={rule.match}"
                ]
                result.decision = Decision(rule.action)
                if result.decision == Decision.DENY:
                    return result
                by_rule = True
                # "always ask" means it
                result.once = result.once or result.decision == Decision.ASK
                break
        if not by_rule:
            if _match_any(tool, s.always_ask_tools):
                result.decision, result.once = Decision.ASK, True
                result.reasons = [f"'{tool}' is in always_ask_tools"]
            elif kind in EACH_TIME:
                result.decision = Decision.ASK
                result.reasons = [WHY[kind]]
            elif _match_any(tool, s.always_allow_tools):
                result.reasons = [f"'{tool}' is in always_allow_tools"]
            elif asks(MODES.get(s.mode, Level.CAUTIOUS), kind):
                result.decision = Decision.ASK
                result.reasons = [WHY[kind]]
            elif assessment.standing and not clean:
                result.decision, result.once = Decision.ASK, True
                result.reasons = [STANDING]

        if (
            s.taint_tracking
            and tainted
            and assessment.egress
            and not assessment.egress_configured
            and not address_seen
            and not host_allowed(assessment.egress_target, s.egress_allowlist)
        ):
            target = assessment.egress_target or "an unknown destination"
            result.reasons.append(
                f"private data was read earlier in this conversation and '{tool}' can send data to "
                f"{target}, which is not on sentinel.egress_allowlist"
            )
            if assessment.reads_address and result.decision == Decision.ALLOW:
                result.decision, result.unknown_page = Decision.DENY, True
            elif result.decision == Decision.ALLOW or not result.once:
                result.decision = Decision.ASK
                if not result.once:
                    # a yes to commands or to the screen was not a yes to this
                    result.kind = Kind.SHARE
                    result.place = assessment.egress_target or tool
        result.reasons.extend(assessment.warnings)
        return result


STANDING = (
    "it writes an instruction later work goes by, and something from outside was read in this "
    "conversation, or nobody started this run"
)
#: the reason on the card and in the log, one line a kind
WHY: dict[Kind, str] = {
    Kind.READ: "it looks something up",
    Kind.CHANGE: "it creates or changes something",
    Kind.REPLACE: "it changes something that was there before",
    Kind.COMMAND: "it runs a command",
    Kind.SCREEN: "it uses a screen or another device",
    Kind.SHARE: "it can pass on private data",
    Kind.SEND: "it sends or publishes in your name",
    Kind.BUY: "it buys or books",
    Kind.DESTROY: "it deletes for good or can do damage",
}

__all__ = ["WHY", "Decision", "Policy", "PolicyResult", "host_allowed"]
