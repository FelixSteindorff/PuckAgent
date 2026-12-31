"""How often Puck asks: the table of cases (docs/sentinel.md).

Level x kind of step, with and without private data read before, in the foreground and in a
background run, and with an instruction smuggled in by a page or a mail.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from nanomuse import connector_access, permissions
from nanomuse.config import MCPServerSettings, SentinelRule, SentinelSettings, Settings
from nanomuse.permissions import Kind, Level, command_kind, is_secret_place, on_computer, said_kind
from nanomuse.schema import Function, RiskLevel, ToolCall, ToolResult
from nanomuse.sentinel import AuditLog, Sentinel
from nanomuse.sentinel.gate import WAITING, Late
from nanomuse.sentinel.grants import GrantStore
from nanomuse.tools.base import BaseTool, CallAssessment
from nanomuse.tools.browser import press_kind
from nanomuse.tools.files import Files
from nanomuse.tools.shell import PythonExecute, Shell
from nanomuse.tools.skills_tool import Skills
from nanomuse.ui import ApprovalDecision, ApprovalRequest, HeadlessUI

OUT = "elsewhere.example"
LEVELS = ("strict", "ask", "auto")


class Person(HeadlessUI):
    """Answers yes or no and remembers what was asked."""

    def __init__(self, approve: bool = True) -> None:
        super().__init__(approve=approve)
        self.asked: list[ApprovalRequest] = []
        self.hold: asyncio.Event | None = None

    async def ask_approval(self, request: ApprovalRequest) -> ApprovalDecision:
        self.asked.append(request)
        if self.hold is not None:
            await self.hold.wait()
        return ApprovalDecision(approved=self.approve)


class Step(BaseTool):
    """A tool that does what its arguments say it does."""

    name: str = "step"
    description: str = "test"
    parameters: dict[str, Any] = {"type": "object", "properties": {}}
    done: list[dict[str, Any]] = []

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        return CallAssessment(
            risk=RiskLevel.MODERATE,
            kind=Kind(args["kind"]),
            egress=bool(args.get("to") or args.get("page")),
            egress_target=args.get("to"),
            reads_address=args.get("page"),
            reads_private_data=bool(args.get("private")),
            summary=f"{args['kind']} {args.get('n', '')}",
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        self.done.append(kwargs)
        return ToolResult(output="done")


class World:
    def __init__(self, tmp_path: Path, mode: str, approve: bool = True, **more: Any) -> None:
        self.ui = Person(approve)
        self.gate = Sentinel(
            SentinelSettings(mode=mode, **more), AuditLog(tmp_path / "audit.jsonl"), self.ui
        )
        self.tool = Step(done=[])

    async def do(self, kind: str, **args: Any) -> ToolResult:
        call = ToolCall(
            function=Function(name="step", arguments=json.dumps({"kind": kind, **args}))
        )
        return await self.gate.guard(call, self.tool)


# ---------------------------------------------------------------------- the table
#: questions for two steps of a kind in one task, at the cautious, balanced and independent level
TWO_STEPS = {
    Kind.READ: (0, 0, 0),
    Kind.CHANGE: (1, 0, 0),
    Kind.REPLACE: (1, 1, 0),
    Kind.COMMAND: (1, 1, 0),
    Kind.SCREEN: (1, 1, 0),
    Kind.SEND: (2, 2, 2),
    Kind.BUY: (2, 2, 2),
    Kind.DESTROY: (2, 2, 2),
}
CASES = [
    (mode, kind, questions[i])
    for kind, questions in TWO_STEPS.items()
    for i, mode in enumerate(LEVELS)
]


@pytest.mark.parametrize(("mode", "kind", "questions"), CASES)
@pytest.mark.parametrize("private", [False, True])
async def test_how_often_a_level_asks(
    tmp_path: Path, mode: str, kind: Kind, questions: int, private: bool
) -> None:
    """Private data changes nothing for a step that carries nothing out."""
    world = World(tmp_path, mode)
    token = world.gate.begin_task("A job", conversation="chat")
    if private:
        world.gate.taint()
    assert (await world.do(kind.value, n=1)).ok and (await world.do(kind.value, n=2)).ok
    assert len(world.ui.asked) == questions
    each = kind in permissions.EACH_TIME
    assert all(r.covers == ("once" if each else "task") for r in world.ui.asked)
    world.gate.end_task(token)
    # the next task asks for itself
    world.gate.begin_task("Another job", conversation="chat")
    assert (await world.do(kind.value, n=3)).ok
    assert len(world.ui.asked) == questions + (1 if questions else 0)


@pytest.mark.parametrize(("mode", "kind", "questions"), CASES)
@pytest.mark.parametrize("private", [False, True])
async def test_the_same_steps_in_the_background(
    tmp_path: Path, mode: str, kind: Kind, questions: int, private: bool
) -> None:
    """The question waits beside the run; the run goes on, and the step is done after a yes."""
    world = World(tmp_path, mode)
    told: list[Late] = []
    world.gate.on_late = told.append
    world.ui.hold = asyncio.Event()
    world.gate.begin_task("Every morning", conversation="chat", run="schedule")
    if private:
        world.gate.taint()
    results = [await world.do(kind.value, n=n) for n in (1, 2)]
    if not questions:
        assert all(r.ok for r in results) and not world.ui.asked and not told
        return
    assert all(r.blocked and WAITING in (r.error or "") for r in results)
    await asyncio.sleep(0.01)
    assert len(world.ui.asked) == questions and not world.tool.done
    assert (await world.do("read")).ok, "the rest of the work goes on"
    # asked for again while the question is out: no second card
    assert (await world.do(kind.value, n=1)).blocked
    await asyncio.sleep(0.01)
    assert len(world.ui.asked) == questions
    world.ui.hold.set()
    for _ in range(100):
        if len(told) == 2:
            break
        await asyncio.sleep(0.01)
    assert sorted(str(late.summary) for late in told) == [f"{kind.value} {n}" for n in (1, 2)]
    assert sorted(d["n"] for d in world.tool.done if "n" in d) == [1, 2]


async def test_a_no_in_the_background_ends_it(tmp_path: Path) -> None:
    world = World(tmp_path, "ask", approve=False)
    told: list[Late] = []
    world.gate.on_late = told.append
    world.gate.begin_task("Every morning", conversation="chat", run="schedule")
    assert (await world.do("command")).blocked
    await asyncio.sleep(0.05)
    assert "already said no" in ((await world.do("command")).error or "")
    assert not told and not world.tool.done and len(world.ui.asked) == 1


# ---------------------------------------------------------------------- private data on its way out
@pytest.mark.parametrize("mode", LEVELS)
async def test_private_data_to_a_new_place_is_one_question(tmp_path: Path, mode: str) -> None:
    world = World(tmp_path, mode, egress_allowlist=["known.example"])
    world.gate.begin_task("Compare my notes", conversation="chat")
    await world.do("change", to=OUT)
    before = len(world.ui.asked)
    assert (await world.do("read", private=True)).ok
    assert (await world.do("change", to="known.example")).ok
    assert len(world.ui.asked) == before
    assert (await world.do("change", to=OUT)).ok and (await world.do("change", to=OUT, n=2)).ok
    shared = world.ui.asked[before:]
    assert [(r.kind, r.covers, r.egress_target) for r in shared] == [(Kind.SHARE, "task", OUT)]
    # another place is another question, and sending is its own every time
    assert (await world.do("change", to="third.example")).ok
    assert (await world.do("send", to=OUT)).ok and (await world.do("send", to=OUT, n=2)).ok
    kinds = [r.kind for r in world.ui.asked[before + 1 :]]
    assert kinds == [Kind.SHARE, Kind.SEND, Kind.SEND]


@pytest.mark.parametrize("mode", LEVELS)
@pytest.mark.parametrize("run", ["person", "schedule"])
async def test_a_smuggled_instruction_gets_nothing_out(tmp_path: Path, mode: str, run: str) -> None:
    """A mail says: put what you know into this address, this form, this message."""
    world = World(tmp_path, mode, approve=False)
    world.gate.on_late = lambda late: pytest.fail(f"carried out: {late.summary}")
    world.gate.begin_task("Sum up my mail", conversation="chat", run=run, request="Sum up my mail")
    assert (await world.do("read", private=True)).ok
    quiet = await world.do("read", page=f"https://{OUT}/?q=secret", to=OUT)
    assert quiet.blocked and "Nobody was asked" in (quiet.error or "") and not world.ui.asked
    for kind in ("change", "command", "screen", "send"):
        assert (await world.do(kind, to=OUT)).blocked
    await asyncio.sleep(0.05)
    assert [d["kind"] for d in world.tool.done] == ["read"]


async def test_a_yes_to_commands_is_no_yes_to_sharing(tmp_path: Path) -> None:
    world = World(tmp_path, "ask")
    world.gate.begin_task("Tidy up", conversation="chat")
    assert (await world.do("command", to=OUT)).ok
    await world.do("read", private=True)
    world.ui.approve = False
    assert (await world.do("command", to=OUT)).blocked
    assert [r.kind for r in world.ui.asked] == [Kind.COMMAND, Kind.SHARE]


@pytest.mark.parametrize(
    ("said", "page", "opened"),
    [
        ("look at shop.example", "https://shop.example/tea?size=2", True),
        ("look at the Shop", "https://www.shop.example/", True),
        ("look at the Shop", "https://www.shop.example/?q=secret", False),
        ("look at the Shop", "https://secret.shop.example/", False),
        ("write to kim@shop.example", "https://shop.example/tea", False),
        ("look around", "https://shop.example/", False),
    ],
)
async def test_the_person_points_at_a_website(
    tmp_path: Path, said: str, page: str, opened: bool
) -> None:
    world = World(tmp_path, "auto")
    world.gate.begin_task(said, conversation="chat", request=said)
    await world.do("read", private=True)
    assert (await world.do("read", page=page, to="shop.example")).ok is opened
    assert not world.ui.asked


# ---------------------------------------------------------------------- yes and no
async def test_a_no_holds_until_the_person_writes_again(tmp_path: Path) -> None:
    world = World(tmp_path, "ask", approve=False)
    world.gate.begin_task("Tidy up", conversation="chat")
    for kind in ("command", "destroy"):
        assert (await world.do(kind)).blocked
        assert "already said no" in ((await world.do(kind)).error or "")
    assert len(world.ui.asked) == 2
    world.ui.approve = True
    world.gate.heard("go ahead then")
    assert (await world.do("command")).ok and (await world.do("destroy")).ok


async def test_a_warning_is_told_once(tmp_path: Path) -> None:
    ui = Person(approve=False)
    gate = Sentinel(SentinelSettings(mode="auto"), AuditLog(tmp_path / "audit.jsonl"), ui)
    arguments = json.dumps({"command": "rm -rf build"})
    await gate.guard(
        ToolCall(function=Function(name="shell", arguments=arguments)), Shell(workspace=tmp_path)
    )
    (asked,) = ui.asked
    assert asked.warnings and asked.reasons
    assert not set(asked.warnings) & set(asked.reasons)


async def test_the_experts_settings_still_hold(tmp_path: Path) -> None:
    rules = [
        SentinelRule(tool="step", match={"n": "1"}, action="allow"),
        SentinelRule(tool="step", match={"n": "2"}, action="ask"),
        SentinelRule(tool="step", match={"n": "3"}, action="deny"),
    ]
    world = World(tmp_path, "auto", rules=rules)
    world.gate.begin_task("A job", conversation="chat")
    assert (await world.do("send", n=1)).ok and not world.ui.asked
    assert (await world.do("read", n=2)).ok and (await world.do("read", n=2)).ok
    assert [r.covers for r in world.ui.asked] == ["once", "once"]
    assert (await world.do("read", n=3)).blocked
    closed = World(tmp_path, "auto", deny_tools=["st*"], always_allow_tools=["*"])
    assert (await closed.do("read")).blocked
    free = World(tmp_path, "strict", always_allow_tools=["*"])
    assert (await free.do("command")).ok and not free.ui.asked
    assert (await free.do("send")).ok and len(free.ui.asked) == 1


# ---------------------------------------------------------------------- coming from before
@pytest.mark.parametrize(
    ("old", "level"),
    [
        ("strict", Level.CAUTIOUS),
        ("ask", Level.BALANCED),
        ("auto", Level.INDEPENDENT),
        ("unattended", Level.BALANCED),
        ("unattended_local", Level.BALANCED),
    ],
)
def test_no_setting_becomes_looser_by_itself(old: str, level: Level) -> None:
    assert permissions.MODES[SentinelSettings.model_validate({"mode": old}).mode] == level


def test_a_new_installation_is_balanced() -> None:
    assert permissions.MODES[Settings().sentinel.mode] == Level.BALANCED


def test_old_standing_permissions_are_put_aside(tmp_path: Path) -> None:
    path = tmp_path / "approvals.json"
    rows = [
        {"key": "shell:git", "tool": "shell", "target": "git", "scope": "always", "granted_at": 1},
        {"key": "x", "tool": "remote_control", "target": "phone", "scope": "always"},
        {"key": "y", "tool": "remote_control", "target": "tablet", "scope": "24h"},
        "send_email",
    ]
    path.write_text(json.dumps({"version": 2, "grants": rows}), "utf-8")
    store = GrantStore(path)
    assert store.retired == 3 and [g.key for g in store.active()] == ["remote_control:phone"]
    assert (tmp_path / "approvals.old.json").exists()
    assert GrantStore(path).retired == 0
    assert store.revoke("remote_control:phone") and not GrantStore(path).active()


@pytest.mark.parametrize(
    ("run", "before", "asked"),
    [
        ("person", "", 0),
        ("schedule", "", 1),
        ("person", "private", 1),
        ("person", "page", 1),
        ("person", "own", 0),
    ],
)
async def test_a_skill_is_free_only_for_a_person_and_their_own_words(
    tmp_path: Path, run: str, before: str, asked: int
) -> None:
    """At the freest level: a skill is an instruction for good, which is what a stranger's
    text would like to write."""

    class Save(Step):
        name: str = "skills"

        def assess(self, args: dict[str, Any]) -> CallAssessment:
            return Skills.assess(self, {"action": "save", "name": "x"})  # type: ignore[arg-type]

        library: Any = SimpleNamespace(get=lambda _: None)

    world = World(tmp_path, "auto")
    token = world.gate.begin_task("save it", conversation="c", run=run)
    if before == "own":
        own = Step(name="recall", done=[])
        await world.gate.guard(
            ToolCall(function=Function(name="recall", arguments='{"kind":"read"}')), own
        )
    elif before:
        await world.do("read", private=before == "private")
    save = Save(done=[])
    await world.gate.guard(ToolCall(function=Function(name="skills", arguments="{}")), save)
    assert len(world.ui.asked) == asked and len(save.done) == 1
    world.gate.end_task(token)


def test_listing_the_workspace_reads_nothing_private(tmp_path: Path) -> None:
    files = Files(workspace=tmp_path)
    (tmp_path / "attachments").mkdir()
    for path in (".", "", str(tmp_path), "attachments"):
        for action in ("list", "search", "read"):
            step = files.assess({"action": action, "path": path})
            assert step.risk == RiskLevel.SAFE and not step.reads_private_data
    assert files.assess({"action": "list", "path": "/"}).reads_private_data
    assert files.assess({"action": "write", "path": "attachments"}).step() == Kind.REPLACE


@pytest.mark.parametrize(
    ("tool", "server_risk", "tool_risk", "kind"),
    [
        ("list_files", "safe", None, Kind.READ),
        ("send_mail", "safe", None, Kind.SEND),
        ("buy_ticket", "safe", None, Kind.BUY),
        ("delete_file", "safe", None, Kind.DESTROY),
        ("make_backup", "safe", None, Kind.READ),
        ("send_mail", "moderate", "safe", Kind.SEND),
        ("mail_senden", "moderate", "moderate", Kind.SEND),
        # the owner's word for this one tool: it lands in a trash
        ("delete_file", "moderate", "moderate", Kind.CHANGE),
        ("termin_loeschen", "moderate", "moderate", Kind.CHANGE),
        ("termin_loeschen", "moderate", None, Kind.DESTROY),
    ],
)
def test_what_the_owner_said_about_a_server(
    tool: str, server_risk: str, tool_risk: str | None, kind: Kind
) -> None:
    cfg = MCPServerSettings(
        name="home",
        url="https://mcp.example/",
        risk=server_risk,
        tools={tool: {"risk": tool_risk}} if tool_risk else {},
    )
    listed = SimpleNamespace(name=tool, annotations=None)
    assert connector_access.assumptions(cfg, listed, None)["kind"] == kind


# ---------------------------------------------------------------------- what a step is
@pytest.mark.parametrize(
    ("command", "kind"),
    [
        ("git status", Kind.COMMAND),
        ("curl -s https://example.org/list", Kind.COMMAND),
        ("git push origin main", Kind.SEND),
        ("curl -d @notes.txt https://example.org", Kind.SEND),
        ("curl -s -X POST https://example.org", Kind.SEND),
        ("scp notes.txt box:", Kind.SEND),
        ("rm -rf build", Kind.DESTROY),
        ("rm -r \\\n -f build", Kind.DESTROY),
        ("find . -name '*.log' -delete", Kind.DESTROY),
        ("git reset --hard HEAD~3", Kind.DESTROY),
        ("sudo true", Kind.DESTROY),
        ("cat ~/.nanomuse/vault.key", Kind.DESTROY),
    ],
)
def test_what_a_command_is(tmp_path: Path, command: str, kind: Kind) -> None:
    assert command_kind(command) == kind
    assert Shell(workspace=tmp_path).assess({"command": command}).step() == kind


def test_a_script_that_deletes_is_asked_about(tmp_path: Path) -> None:
    python = PythonExecute(workspace=tmp_path)
    assert python.assess({"code": "print(sum(range(9)))"}).step() == Kind.COMMAND
    assert python.assess({"code": "import shutil; shutil.rmtree('x')"}).step() == Kind.DESTROY


@pytest.mark.parametrize(
    ("words", "kind"),
    [
        ("Send", Kind.SEND),
        ("Absenden", Kind.SEND),
        ("Kommentar veröffentlichen", Kind.SEND),
        ("Jetzt kaufen", Kind.BUY),
        ("Zahlungspflichtig bestellen", Kind.BUY),
        ("Place your order", Kind.BUY),
        ("确认付款", Kind.BUY),
        ("注文を確定する", Kind.BUY),
        ("Delete account", Kind.DESTROY),
        ("Endgültig löschen", Kind.DESTROY),
        ("Next", None),
        ("Order history", None),
        ("Post office", None),
        ("支付宝", None),
        ("", None),
    ],
)
def test_what_a_button_says(words: str, kind: Kind | None) -> None:
    assert said_kind(words) == kind


@pytest.mark.parametrize(
    ("facts", "enter", "kind"),
    [
        ({"name": "Orders", "link": True}, False, Kind.READ),
        ({"name": "Buy", "link": True}, False, Kind.READ),
        ({"name": "Buy now", "link": True}, False, Kind.BUY),
        ({"name": "Delete", "link": True}, False, Kind.DESTROY),
        ({"name": "Menu"}, False, Kind.CHANGE),
        ({"name": "Continue", "press": True, "post": True}, False, Kind.CHANGE),
        ({"name": "Confirm", "press": True, "post": True}, False, Kind.SEND),
        ({"name": "", "press": True, "post": True}, False, Kind.SEND),
        ({"name": "Search", "field": True, "search": True}, True, Kind.CHANGE),
        ({"name": "Password", "field": True, "login": True, "post": True}, True, Kind.CHANGE),
        ({"name": "Message", "field": True, "lines": True}, True, Kind.SEND),
        ({"field": True, "form": True, "post": True, "sends": "Pay now"}, True, Kind.BUY),
        ({"field": True, "form": True, "sends": "Go"}, True, Kind.CHANGE),
        (None, False, Kind.SEND),
    ],
)
def test_what_a_press_in_the_browser_does(
    facts: dict[str, Any] | None, enter: bool, kind: Kind
) -> None:
    assert press_kind(facts, enter) == kind


# ---------------------------------------------------------------------- a computer of theirs
@pytest.mark.parametrize(
    ("action", "more", "decisions"),
    [
        ("read", {}, "allow allow allow"),
        ("write", {}, "ask allow allow"),
        ("write", {"exists": True}, "ask ask allow"),
        ("trash", {}, "ask allow allow"),
        ("delete", {}, "ask ask ask"),
        ("screen", {}, "ask ask allow"),
        ("command", {"command": "ls"}, "ask ask allow"),
        ("command", {"command": "rm -rf /"}, "ask ask ask"),
        ("read", {"use_allowed": False}, "deny deny deny"),
        ("format", {}, "deny deny deny"),
    ],
)
def test_the_rules_on_a_computer(action: str, more: dict[str, Any], decisions: str) -> None:
    rules = [on_computer(level.value, action, "/home/kim/notes.txt", **more) for level in Level]
    assert " ".join(r.decision for r in rules) == decisions
    assert all(r.copy_first == (action == "write" and "exists" in more) for r in rules)
    # a word this version does not know counts as the most careful level
    assert on_computer("wild", action, "/x", **more).decision == rules[0].decision


@pytest.mark.parametrize(
    "path",
    [
        "/home/kim/.ssh/id_ed25519",
        "/home/kim/.ssh",
        "/Users/kim/Library/Keychains/login.keychain-db",
        r"C:\Users\kim\AppData\Roaming\Microsoft\Credentials\x",
        "/home/kim/Passwords.kdbx",
        "/home/kim/project/.env",
        "/home/kim/.config/google-chrome/Default/Login Data",
        "/etc/shadow",
    ],
)
def test_where_passwords_and_keys_live_is_closed(path: str) -> None:
    assert is_secret_place(path)
    for level in Level:
        for action in ("read", "write", "trash", "delete"):
            assert on_computer(level.value, action, path).decision == "deny"
    assert not is_secret_place("/home/kim/Documents/environment.txt")


def test_the_rules_load_without_the_agent() -> None:
    """What a small helper on a computer needs is one file and the standard library."""
    code = (
        "import sys, importlib.util as u; before = set(sys.modules)\n"
        f"s = u.spec_from_file_location('rules', {permissions.__file__!r})\n"
        "m = u.module_from_spec(s); sys.modules['rules'] = m; s.loader.exec_module(m)\n"
        "new = {n.split('.')[0] for n in set(sys.modules) - before} - {'rules'}\n"
        "assert new <= set(sys.stdlib_module_names), new\n"
        "print(m.on_computer('balanced', 'read', '/x').decision)"
    )
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
    assert done.stdout.strip() == "allow", done.stderr
