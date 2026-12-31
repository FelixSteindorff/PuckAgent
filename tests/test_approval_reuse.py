from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from nanomuse.config import SentinelSettings
from nanomuse.llm.mock import MockLLM
from nanomuse.schema import Function, RiskLevel, ToolCall, ToolResult
from nanomuse.sentinel import AuditLog, Sentinel
from nanomuse.sentinel.gate import current_task
from nanomuse.tools.base import BaseTool, CallAssessment
from nanomuse.ui import ApprovalDecision, ApprovalRequest, HeadlessUI


class Probe(BaseTool):
    name: str = "approval_probe"
    description: str = "Record the approved arguments without external effects."

    def assess(self, args: dict[str, Any]) -> CallAssessment:
        return CallAssessment(
            risk=RiskLevel.MODERATE,
            summary="Record arguments",
            target=args.get("target"),
            egress=bool(args.get("host")),
            egress_target=args.get("host"),
            warnings=["requires individual approval"] if args.get("warning") else [],
        )

    async def execute(self, **args: Any) -> ToolResult:
        return ToolResult(output=json.dumps(args))


def call(**args: Any) -> ToolCall:
    return ToolCall(function=Function(name="approval_probe", arguments=json.dumps(args)))


class HeldApprovalUI(HeadlessUI):
    """Keep the first card pending while another call reaches the gate."""

    def __init__(self, approved: bool = True) -> None:
        super().__init__()
        self.approved = approved
        self.requests: list[ApprovalRequest] = []
        self.shown = asyncio.Event()
        self.release = asyncio.Event()

    async def ask_approval(self, request: ApprovalRequest) -> ApprovalDecision:
        self.requests.append(request)
        if len(self.requests) == 1:
            self.shown.set()
            await self.release.wait()
        return ApprovalDecision(approved=self.approved)


def gate_for(tmp_path: Path, ui: HeadlessUI) -> Sentinel:
    return Sentinel(
        SentinelSettings(mode="strict"),
        AuditLog(tmp_path / "audit.jsonl"),
        ui,
        persistent_approvals_file=tmp_path / "approvals.json",
    )


@pytest.mark.parametrize(("args", "cards"), [({}, 1), ({"warning": True}, 2)])
async def test_calls_at_the_same_time_share_one_question(
    tmp_path: Path, args: dict[str, Any], cards: int
) -> None:
    ui = HeldApprovalUI()
    gate = gate_for(tmp_path, ui)
    gate.begin_task("List tasks", conversation="chat-a")
    first = asyncio.create_task(gate.guard(call(target="a", **args), Probe()))
    await ui.shown.wait()
    second = asyncio.create_task(gate.guard(call(target="b", **args), Probe()))
    await asyncio.sleep(0)
    assert len(ui.requests) == 1
    ui.release.set()
    assert all(result.ok for result in await asyncio.gather(first, second))
    assert len(ui.requests) == cards
    assert {request.covers for request in ui.requests} == {"once" if args else "task"}


async def test_a_waiting_call_sees_a_tool_closed_meanwhile(tmp_path: Path) -> None:
    ui = HeldApprovalUI()
    gate = gate_for(tmp_path, ui)
    gate.begin_task("List tasks")
    first = asyncio.create_task(gate.guard(call(), Probe()))
    await ui.shown.wait()
    second = asyncio.create_task(gate.guard(call(), Probe()))
    await asyncio.sleep(0)
    gate.settings.deny_tools = ["approval_probe"]
    ui.release.set()
    results = await asyncio.gather(first, second)
    assert results[0].ok and not results[1].ok
    assert len(ui.requests) == 1


async def test_another_chat_does_not_wait_for_an_unanswered_card(tmp_path: Path) -> None:
    ui = HeldApprovalUI()
    gate = gate_for(tmp_path, ui)
    token = gate.begin_task("First chat", conversation="chat-a")
    first = asyncio.create_task(gate.guard(call(), Probe()))
    gate.end_task(token)
    await ui.shown.wait()
    gate.begin_task("Other chat", conversation="chat-b")
    assert (await asyncio.wait_for(gate.guard(call(), Probe()), timeout=1)).ok
    assert len(ui.requests) == 2
    ui.release.set()
    await first


async def test_waiting_call_sees_private_data_read_meanwhile(tmp_path: Path) -> None:
    ui = HeldApprovalUI()
    gate = gate_for(tmp_path, ui)
    token = gate.begin_task("Check a report", conversation="chat-a")
    try:
        first = asyncio.create_task(gate.guard(call(), Probe()))
        await ui.shown.wait()
        second = asyncio.create_task(gate.guard(call(host="outside.example"), Probe()))
        await asyncio.sleep(0)
        gate.taint()
        ui.release.set()
        assert all(result.ok for result in await asyncio.gather(first, second))
        assert len(ui.requests) == 2
        assert any("private data" in reason for reason in ui.requests[-1].reasons)
    finally:
        gate.end_task(token)


async def test_idle_locks_do_not_accumulate_for_standalone_runs(tmp_path: Path) -> None:
    ui = HeldApprovalUI()
    ui.release.set()
    gate = gate_for(tmp_path, ui)
    for _ in range(20):
        token = gate.begin_task("One standalone run")
        try:
            assert (await gate.guard(call(), Probe())).ok
        finally:
            gate.end_task(token)
    assert not gate._approval_locks


async def test_cancelling_pending_approval_does_not_leave_the_tool_locked(tmp_path: Path) -> None:
    ui = HeldApprovalUI(approved=False)
    gate = gate_for(tmp_path, ui)
    first = asyncio.create_task(gate.guard(call(), Probe()))
    await ui.shown.wait()
    second = asyncio.create_task(gate.guard(call(), Probe()))
    await asyncio.sleep(0)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert not (await second).ok
    assert len(ui.requests) == 2
    assert not gate.active_grants()


async def test_application_permissions_also_recheck_after_waiting(tmp_path: Path) -> None:
    ui = HeldApprovalUI()
    gate = gate_for(tmp_path, ui)
    gate.begin_task("Write a letter")
    first = asyncio.create_task(gate.allow_app("org.example.Editor", "Editor"))
    await ui.shown.wait()
    second = asyncio.create_task(gate.allow_app("org.example.Viewer", "Viewer"))
    await asyncio.sleep(0)
    ui.release.set()
    assert all(await asyncio.gather(first, second))
    assert len(ui.requests) == 1


async def test_approval_ui_cannot_change_the_executed_arguments(tmp_path: Path) -> None:
    ui = HeldApprovalUI()
    gate = gate_for(tmp_path, ui)
    running = asyncio.create_task(gate.guard(call(payload={"action": "read"}), Probe()))
    await ui.shown.wait()
    ui.requests[0].args["payload"]["action"] = "delete"
    ui.release.set()
    result = await running
    assert json.loads(result.output) == {"payload": {"action": "read"}}


def test_task_marks_incomplete_purpose_and_carries_the_execution_model(tmp_path: Path) -> None:
    gate = gate_for(tmp_path, HeadlessUI())
    llm = MockLLM([])
    token = gate.begin_task("x" * 201, conversation="chat-a", execution_llm=llm)
    try:
        task = current_task()
        assert task is not None
        assert task.purpose == "x" * 200 and task.purpose_truncated
        assert task.execution_llm is llm
    finally:
        gate.end_task(token)
