"""The helper on a person's computer: what it does, asks about and refuses at each level, what no
yes opens, the copy before a replacement, and who may answer (docs/desktop-thin.md, H1)."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from nanomuse.helper import questions as questions_module
from nanomuse.helper import words, work
from nanomuse.helper.box import Box
from nanomuse.helper.core import Helper
from nanomuse.helper.questions import Questions
from nanomuse.helper.rules import (
    ACTIONS,
    SHOWN_WHOLE,
    Closed,
    judge,
    only_shown,
    starts_by_itself,
)
from nanomuse.hub.actions import ActionError
from nanomuse.hub.client import IncomingCall
from nanomuse.permissions import Kind

SERVER = {"id": "server-1", "name": "Puck", "kind": "computer"}
PHONE = {"id": "phone-1", "name": "Phone", "kind": "phone"}
LEVELS = ("cautious", "balanced", "independent")
posix = pytest.mark.skipif(os.name == "nt", reason="POSIX paths and shell")


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


class Wire:
    def __init__(self) -> None:
        self.frames: list[dict[str, Any]] = []

    async def _send(self, frame: dict[str, Any]) -> None:
        self.frames.append(frame)


class Desk:
    """A helper with a home of its own, and the app and the phone beside it."""

    def __init__(self, tmp: Path, level: str = "cautious", boxed: bool | None = False):
        self.home = Path(os.path.realpath(tmp)) / "home"
        self.home.mkdir(exist_ok=True)
        self.folder = self.home / ".config" / "Puck" / "helper"
        self.folder.mkdir(parents=True, exist_ok=True)
        if level != "cautious":
            (self.folder / "level.json").write_text(json.dumps({"level": level, "wanted": level}))
        self.told: list[dict[str, Any]] = []
        self.pushed: list[dict[str, Any]] = []
        #: what the person at the computer says; None is nobody there
        self.says: bool | None = None
        self.helper = Helper(
            folder=self.folder,
            server=SERVER["id"],
            name="Desk",
            closed=[self.home / ".config" / "Puck"],
            tell=self._tell,
            push=self._push,
            lang="de",
            home=self.home,
        )
        if boxed is not None:
            self.helper.box._works = boxed

    def _tell(self, message: dict[str, Any]) -> None:
        self.told.append(message)
        if message["type"] == "ask" and self.says is not None:
            says = self.says
            asyncio.get_running_loop().call_soon(
                lambda: self.helper.questions.answer(message["id"], says, "computer")
            )

    async def _push(self, body: dict[str, Any]) -> bool:
        self.pushed.append(body)
        return True

    @property
    def asked(self) -> list[dict[str, Any]]:
        return [m for m in self.told if m["type"] == "ask"]

    async def call(
        self, action: str, sender: dict[str, Any] = SERVER, **args: Any
    ) -> dict[str, Any]:
        wire = Wire()
        call = IncomingCall("c1", sender, action, args, wire)  # type: ignore[arg-type]
        await self.helper.on_call(call)
        assert len(wire.frames) == 1, "a call is answered once"
        return wire.frames[0]


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nobody answering takes a moment and not three minutes."""
    monkeypatch.setattr(questions_module, "STEP_S", 0.2)
    monkeypatch.setattr(Questions.ask, "__kwdefaults__", {"about": None, "seconds": 0.2, "app": ""})


# ---------------------------------------------------------------------- the table
#: action, arguments, and what each of the three levels does with it
STEPS: list[tuple[str, dict[str, Any], tuple[str, str, str]]] = [
    ("files", {"path": "{home}"}, ("allow", "allow", "allow")),
    ("file.get", {"path": "{home}/old.txt"}, ("allow", "allow", "allow")),
    ("file.put", {"path": "{home}/new.txt", "data": b64("x")}, ("ask", "allow", "allow")),
    (
        "file.put",
        {"path": "{home}/old.txt", "data": b64("x"), "force": True},
        ("ask", "ask", "allow"),
    ),
    ("file.put", {"path": "{home}/.bashrc", "data": b64("x")}, ("ask", "ask", "ask")),
    ("shell", {"command": "echo hi", "cwd": "{home}"}, ("ask", "ask", "allow")),
    ("shell", {"command": "rm old.txt", "cwd": "{home}"}, ("ask", "ask", "ask")),
    ("shell", {"command": "git push", "cwd": "{home}"}, ("ask", "ask", "ask")),
    ("shell", {"command": "sudo true", "cwd": "{home}"}, ("ask", "ask", "ask")),
    ("shell", {"command": "cat .ssh/id_rsa", "cwd": "{home}"}, ("deny", "deny", "deny")),
    ("file.get", {"path": "{home}/.ssh/id_rsa"}, ("deny", "deny", "deny")),
    ("files", {"path": "{home}/.config/Puck"}, ("deny", "deny", "deny")),
    (
        "file.put",
        {"path": "{home}/.config/Puck/helper/level.json", "data": b64("{}"), "force": True},
        ("deny", "deny", "deny"),
    ),
]


def filled(args: dict[str, Any], home: Path) -> dict[str, Any]:
    return {k: v.replace("{home}", str(home)) if isinstance(v, str) else v for k, v in args.items()}


@posix
@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("answer", [True, False, None])
@pytest.mark.parametrize("at", range(len(STEPS)))
async def test_each_step_at_each_level_with_each_answer(
    tmp_path: Path, level: str, answer: bool | None, at: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    action, raw, decisions = STEPS[at]
    decision = decisions[LEVELS.index(level)]
    desk = Desk(tmp_path, level)
    # The commands themselves are not the matter here (one of them is sudo), and a box is there.
    monkeypatch.setattr(work, "shell", lambda *a: {"exit_code": 0, "ran": True})
    desk.helper.box._works = True
    (desk.home / "old.txt").write_text("before")
    (desk.home / ".ssh").mkdir()
    (desk.home / ".ssh" / "id_rsa").write_text("PRIVATE")
    desk.says = answer
    done = await desk.call(action, **filled(raw, desk.home))
    assert len(desk.asked) == (1 if decision == "ask" else 0)
    went = decision == "allow" or (decision == "ask" and answer is True)
    assert done["ok"] is went, done
    if not went:
        assert done["error"] == ("forbidden" if decision == "deny" else "not_allowed")
        assert (desk.home / "old.txt").read_text() == "before"
        assert not (desk.home / "new.txt").exists()
        assert "PRIVATE" not in json.dumps(done)
    # every question that was opened is closed again, here and on the phone
    ends = [m for m in desk.told if m["type"] == "closed"]
    assert [m["id"] for m in ends] == [m["id"] for m in desk.asked]
    if desk.asked:
        status = {True: "approved", False: "denied", None: "cancelled"}[answer]
        assert ends[0]["status"] == status
        assert [b["stage"] for b in desk.pushed] == ["approval", "approval_result"]
        assert desk.pushed[1]["status"] == status


async def test_only_the_server_that_gave_the_key_may_call(tmp_path: Path) -> None:
    desk = Desk(tmp_path, "independent")
    for sender in (PHONE, {"id": "other", "name": "Laptop", "kind": "computer"}, {}):
        for action in ACTIONS:
            done = await desk.call(action, sender, level="independent", command="echo hi")
            assert done["error"] == "not_allowed"
    assert not desk.asked


async def test_an_action_of_a_whole_puck_is_refused_in_words(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    for action in ("task", "screen", "coding.send", "chat.send", "connector.call", ""):
        done = await desk.call(action)
        assert done["error"] == "unknown_action" and "helper" in done["message"]


async def test_info_says_that_it_is_a_helper(tmp_path: Path) -> None:
    body = (await Desk(tmp_path, "balanced").call("info"))["body"]
    assert body["helper"] is True and body["level"] == "balanced"
    assert body["actions"] == list(ACTIONS)


# ---------------------------------------------------------------------- what stays closed
@posix
async def test_a_link_into_a_locked_store_leads_nowhere(tmp_path: Path) -> None:
    desk = Desk(tmp_path, "independent")
    desk.says = True
    (desk.home / ".ssh").mkdir()
    (desk.home / ".ssh" / "id_rsa").write_text("PRIVATE")
    (desk.home / "keys").symlink_to(desk.home / ".ssh")
    (desk.home / "notes.txt").symlink_to(desk.home / ".ssh" / "id_rsa")
    (desk.home / "app").symlink_to(desk.home / ".config" / "Puck")
    for action, args in (
        ("files", {"path": f"{desk.home}/keys"}),
        ("file.get", {"path": f"{desk.home}/keys/id_rsa"}),
        ("file.get", {"path": f"{desk.home}/notes.txt"}),
        ("file.put", {"path": f"{desk.home}/keys/new", "data": b64("x")}),
        ("file.put", {"path": f"{desk.home}/notes.txt", "data": b64("x"), "force": True}),
        ("file.put", {"path": f"{desk.home}/app/helper/level.json", "data": "", "force": True}),
        ("file.get", {"path": f"{desk.home}/x/../.ssh/id_rsa"}),
        ("open", {"url": f"{desk.home}/notes.txt"}),
        ("open", {"url": f"file://{desk.home}/notes.txt"}),
        ("open", {"url": f"file://{desk.home}/%2Essh/id_rsa"}),
        ("shell", {"command": "ls", "cwd": f"{desk.home}/keys"}),
        ("shell", {"command": "cat notes.txt", "cwd": str(desk.home)}),
        ("shell", {"command": "cp -r keys /tmp/k", "cwd": str(desk.home)}),
        ("shell", {"command": 'cat "app/helper/level.json"', "cwd": str(desk.home)}),
        ("file.get", {"path": "/proc/self/environ"}),
    ):
        done = await desk.call(action, **args)
        assert done.get("error") == "forbidden", (action, args, done)
    assert not desk.asked
    assert (desk.home / ".ssh" / "id_rsa").read_text() == "PRIVATE"


@posix
async def test_a_link_put_there_while_the_question_is_open_is_not_followed(
    tmp_path: Path,
) -> None:
    desk = Desk(tmp_path)
    (desk.home / ".ssh").mkdir()
    (desk.home / "docs").mkdir()

    def swap(message: dict[str, Any]) -> None:
        if message["type"] == "ask":
            (desk.home / "docs").rmdir()
            (desk.home / "docs").symlink_to(desk.home / ".ssh")
            desk.helper.questions.tell = desk._tell
            asyncio.get_running_loop().call_soon(
                lambda: desk.helper.questions.answer(message["id"], True, "computer")
            )

    desk.helper.questions.tell = swap
    done = await desk.call("file.put", path=f"{desk.home}/docs/authorized_keys", data=b64("x"))
    assert done["error"] == "changed"
    assert list((desk.home / ".ssh").iterdir()) == []


@posix
@pytest.mark.parametrize(
    "command",
    [
        "cat ~/.ssh/id_rsa",
        "cat $HOME/.ssh/config",
        "cat ${HOME}/.aws/credentials",
        "python3 -c \"print(open('.env').read())\"",
        "tar czf /tmp/x.tgz --exclude=y ~/.gnupg",
        "cp ~/.config/Puck/helper/level.json .",
        "cat < .netrc",
        "scp me@host:x ~/.ssh/",
        "PATH=/x:~/.ssh ls",
    ],
)
def test_a_command_that_names_a_closed_place(
    tmp_path: Path, command: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    closed = Closed([tmp_path / ".config" / "Puck"])
    step = judge(
        "independent",
        "shell",
        {"command": command, "cwd": str(tmp_path)},
        closed,
        boxed=True,
        home=tmp_path,
    )
    assert step.rule.decision == "deny" and step.why == "closed"


@posix
@pytest.mark.parametrize(
    "command",
    ["ls", "pip install cookies", "curl https://example.org/ca.pem", "grep -r login .", "make -j4"],
)
def test_an_ordinary_command_names_none(
    tmp_path: Path, command: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    step = judge(
        "independent",
        "shell",
        {"command": command, "cwd": str(tmp_path)},
        Closed(),
        boxed=True,
        home=tmp_path,
    )
    assert step.rule.decision == "allow"


@posix
def test_what_starts_by_itself(tmp_path: Path) -> None:
    dots = tmp_path / "dotfiles"
    dots.mkdir()
    (dots / "zshrc").write_text("")
    (tmp_path / ".zshrc").symlink_to(dots / "zshrc")
    for path in (
        tmp_path / ".bashrc",
        dots / "zshrc",
        tmp_path / ".config/autostart/x.desktop",
        tmp_path / ".config/systemd/user/x.service",
        tmp_path / "work/.git/hooks/pre-commit",
        Path("/etc/cron.d/x"),
    ):
        assert starts_by_itself(path, tmp_path), path
    for path in (tmp_path / "notes.txt", tmp_path / ".config/app/x.ini"):
        assert not starts_by_itself(path, tmp_path), path


@posix
def test_opening_shows_and_does_not_start(tmp_path: Path) -> None:
    for name in ("a.pdf", "a.png", "a.mp3", "a.txt", "a.docx"):
        assert only_shown(tmp_path / name)
    for name in ("a.desktop", "a.sh", "a.html", "a.svg", "a", "a.jar", "a.exe", "a.py"):
        assert not only_shown(tmp_path / name)
        (tmp_path / name).write_text("")

    def decision(url: str) -> str:
        step = judge("balanced", "open", {"url": url}, Closed(), boxed=True, home=tmp_path)
        return step.rule.decision

    assert decision("https://example.org") == decision("mailto:a@example.org") == "allow"
    assert decision("steam://run/1") == decision("javascript:alert(1)") == "ask"
    assert decision(str(tmp_path / "a.desktop")) == "ask"
    assert decision(str(tmp_path)) == "allow"


# ---------------------------------------------------------------------- the copy
@posix
async def test_the_copy_brings_the_old_file_back(tmp_path: Path) -> None:
    desk = Desk(tmp_path, "independent")
    file = desk.home / "run.sh"
    file.write_text("old")
    file.chmod(0o750)
    without = await desk.call("file.put", path=str(file), data=b64("new"))
    assert without["error"] == "exists" and file.read_text() == "old"
    done = await desk.call("file.put", path=str(file), data=b64("new"), force=True)
    assert file.read_text() == "new"
    assert file.stat().st_mode & 0o777 == 0o750
    copy = Path(done["body"]["copy"])
    assert desk.folder in copy.parents and str(copy).endswith(str(file).lstrip("/"))
    assert copy.stat().st_mode & 0o777 == 0o600
    file.write_bytes(copy.read_bytes())
    assert file.read_text() == "old"
    assert [p.name for p in desk.home.iterdir() if "part" in p.name] == []


@posix
async def test_without_a_copy_nothing_is_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = Desk(tmp_path, "independent")
    file = desk.home / "a.txt"
    file.write_text("old")

    def full(*_: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(work.shutil, "copyfileobj", full)
    done = await desk.call("file.put", path=str(file), data=b64("new"), force=True)
    assert done["error"] == "no_copy" and file.read_text() == "old"


def test_old_copies_go_and_nothing_else(tmp_path: Path) -> None:
    for name in ("2020-01-01_00-00-00_abcd", "2999-01-01_00-00-00_abcd", "mine"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "x").write_text("x")
    work.Copies(tmp_path).tidy()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2999-01-01_00-00-00_abcd", "mine"]


# ---------------------------------------------------------------------- how long a yes counts
@posix
async def test_a_yes_counts_for_the_task_and_the_kind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = Desk(tmp_path)
    monkeypatch.setattr(work, "shell", lambda *a: {"exit_code": 0})
    desk.says = True
    run = {"cwd": str(desk.home)}
    await desk.call("shell", command="ls", task="t1", **run)
    await desk.call("shell", command="pwd", task="t1", **run)
    assert len(desk.asked) == 1
    await desk.call("file.put", path=f"{desk.home}/a", data="", task="t1")
    assert len(desk.asked) == 2, "another kind"
    await desk.call("shell", command="ls", task="t2", **run)
    assert len(desk.asked) == 3, "another task"
    await desk.call("shell", command="ls", **run)
    await desk.call("shell", command="ls", **run)
    assert len(desk.asked) == 5, "no task"
    await desk.call("shell", command="rm -r a", task="t1", **run)
    await desk.call("shell", command="rm -r a", task="t1", **run)
    assert len(desk.asked) == 7, "deleting for good, every time"
    now = desk.helper.questions.clock()
    desk.helper.questions.clock = lambda: now + questions_module.HOLDS_S + 1
    await desk.call("shell", command="ls", task="t1", **run)
    assert len(desk.asked) == 8, "after an hour"


@posix
async def test_at_night_a_task_asks_once(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    done = await asyncio.gather(
        *(desk.call("shell", command=f"echo {i}", cwd=str(desk.home), task="t") for i in range(5))
    )
    assert {d["error"] for d in done} == {"not_allowed"}
    assert len(desk.asked) == 1


@posix
async def test_questions_come_one_at_a_time_and_not_without_end(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    done = await asyncio.gather(
        *(desk.call("shell", command="ls", cwd=str(desk.home), task=f"t{i}") for i in range(9))
    )
    assert sorted(d["error"] for d in done).count("busy") == 9 - questions_module.WAITING_MAX
    opened = 0
    for message in desk.told:
        opened += {"ask": 1, "closed": -1}.get(message["type"], 0)
        assert opened in (0, 1)


# ---------------------------------------------------------------------- who answers
@posix
async def test_a_phone_may_answer_and_the_asker_may_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = Desk(tmp_path)
    monkeypatch.setattr(work, "shell", lambda *a: {"exit_code": 0})
    monkeypatch.setitem(Questions.ask.__kwdefaults__, "seconds", 5)
    asking = asyncio.create_task(desk.call("shell", command="ls", cwd=str(desk.home)))
    while not desk.pushed:
        await asyncio.sleep(0.01)
    card = desk.pushed[0]
    assert card["any_device"] is True and "ls" in card["preview"] and "ls" in card["preview_zh"]
    said = {"approval_id": card["approval_id"], "allow": True}
    for other in (SERVER, {"id": "c", "kind": "computer"}, {"id": "server-1", "kind": "phone"}):
        assert (await desk.call("approve", other, **said))["body"] == {"ok": False}
    assert (await desk.call("approve", PHONE, approval_id="other", allow=True))["body"] == {
        "ok": False
    }
    assert not asking.done()
    assert (await desk.call("approve", PHONE, **said))["body"] == {"ok": True}
    assert (await asking)["ok"] is True
    # the second answer comes too late, and the card at the computer is closed
    assert (await desk.call("approve", PHONE, **said))["body"] == {"ok": False}
    assert desk.told[-1] == {"type": "closed", "id": card["approval_id"], "status": "approved"}


@posix
async def test_a_dropped_call_takes_its_question_with_it(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    Questions.ask.__kwdefaults__["seconds"] = 30
    asking = asyncio.create_task(desk.call("shell", command="ls", cwd=str(desk.home)))
    while not desk.asked:
        await asyncio.sleep(0.01)
    asking.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asking
    assert desk.told[-1]["type"] == "closed"
    assert not desk.helper.questions.answer(desk.asked[0]["id"], True, "computer")


# ---------------------------------------------------------------------- what is shown
@posix
async def test_a_question_shows_all_of_it(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    desk.says = False
    await desk.call("shell", command="echo a\u202eb\x1b[2K" + " " * 80 + "&& x {path}", cwd="~")
    text = desk.asked[0]["text"]
    assert "[U+202E]" in text and "[U+001B]" in text and "[80 x" in text
    assert "&& x {path}" in text, "the braces in a command are its own"
    long = await desk.call("shell", command="echo " + "x" * SHOWN_WHOLE, cwd=str(desk.home))
    assert long["error"] == "too_long" and len(desk.asked) == 1


@posix
async def test_what_no_card_can_show_whole_is_asked_at_the_computer_only(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    desk.says = False
    await desk.call("shell", command="echo " + "界" * 6000, cwd=str(desk.home))
    assert len(desk.asked) == 1 and desk.pushed == []


def test_every_sentence_in_every_language() -> None:
    for key, said in words._WORDS.items():
        assert len(said) == len(words.LANGUAGES) and all(said), key
        assert not any(dash in "".join(said) for dash in "\u2013\u2014"), key


# ---------------------------------------------------------------------- the level
async def settle(desk: Desk) -> None:
    while desk.helper._raising is not None:
        await asyncio.sleep(0.01)


async def test_a_freer_level_needs_a_yes_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("nanomuse.helper.core.LEVEL_S", 0.2)
    desk = Desk(tmp_path)
    desk.says = True
    done = await desk.call("level", level="independent")
    assert done["body"] == {"level": "cautious", "wanted": "independent"}, "not before the yes"
    await settle(desk)
    assert desk.helper.level == "independent" and len(desk.asked) == 1
    assert "Selbstständig" in desk.asked[0]["text"]
    await desk.call("level", level="independent")
    assert len(desk.asked) == 1
    # more careful counts at once and without a word
    done = await desk.call("level", level="balanced")
    assert done["body"]["level"] == "balanced" and len(desk.asked) == 1
    again = Desk(tmp_path)
    assert again.helper.level == "balanced", "kept over a restart"


@pytest.mark.parametrize("answer", [False, None])
async def test_a_no_to_a_level_holds_until_the_person_takes_it(
    tmp_path: Path, answer: bool | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("nanomuse.helper.core.LEVEL_S", 0.2)
    desk = Desk(tmp_path)
    desk.says = answer
    for _ in range(3):
        await desk.call("level", level="balanced")
        await settle(desk)
    assert desk.helper.level == "cautious" and len(desk.asked) == 1
    assert desk.told[-1] == {"type": "level", "level": "cautious", "wanted": "balanced"}
    desk.helper.accept_level()
    assert desk.helper.level == "balanced"


async def test_a_level_nobody_knows_and_a_broken_file(tmp_path: Path) -> None:
    desk = Desk(tmp_path, "independent")
    assert (await desk.call("level", level="free"))["error"] == "bad_args"
    (desk.folder / "level.json").write_text("{")
    assert Desk(tmp_path).helper.level == "cautious"
    (desk.folder / "level.json").write_text('["independent"]')
    assert Desk(tmp_path).helper.level == "cautious"


# ---------------------------------------------------------------------- the box
@posix
async def test_without_a_box_every_command_is_asked_about(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = Desk(tmp_path, "independent", boxed=False)
    desk.says = True
    done = await desk.call("shell", command="echo hi", cwd=str(desk.home), task="t")
    assert done["body"]["stdout"] == "hi\n"
    assert len(desk.asked) == 1 and "Passwörtern" in desk.asked[0]["note"]


@pytest.fixture
def boxed(tmp_path: Path) -> Desk:
    desk = Desk(tmp_path, "independent", boxed=None)
    if not desk.helper.box.works():
        pytest.skip(f"no box here: {desk.helper.box.why}")
    return desk


async def test_a_command_finds_the_closed_places_empty(boxed: Desk) -> None:
    home = boxed.home
    for name in (".ssh/id_rsa", "work/.env", "work/a.txt", ".config/Puck/key", ".bashrc"):
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text("PRIVATE")
    script = home / "work" / "look.py"
    script.write_text(
        "import os, socket\n"
        "home = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
        "def tried(name, f):\n"
        "    try: print(name, f())\n"
        "    except OSError as e: print(name, 'no')\n"
        "for n in ('.ssh/id_rsa', 'work/.env', '.config/Puck/key', 'work/a.txt'):\n"
        "    tried(n, lambda: open(os.path.join(home, n)).read())\n"
        "def write(n): open(os.path.join(home, n), 'a').write('x'); return 'written'\n"
        "for n in ('.bashrc', '.config/Puck/key', '.config/Puck/new', 'work/a.txt'):\n"
        "    tried('w ' + n, lambda: write(n))\n"
        "tried('move', lambda: os.rename(home + '/.config', home + '/c'))\n"
        "print('bus', os.path.exists('/run/user/%d/bus' % os.getuid()))\n"
        "print('env', sorted(set(os.environ) & {'DISPLAY', 'DBUS_SESSION_BUS_ADDRESS'}))\n"
        "print('pids', len([p for p in os.listdir('/proc') if p.isdigit()]) < 9)\n"
    )
    done = await boxed.call("shell", command=f"{sys.executable} look.py", cwd=str(home / "work"))
    said = done["body"]["stdout"].splitlines()
    assert said == [
        ".ssh/id_rsa no",
        "work/.env no",
        ".config/Puck/key no",
        "work/a.txt PRIVATE",
        "w .bashrc no",
        "w .config/Puck/key no",
        "w .config/Puck/new no",
        "w work/a.txt written",
        "move no",
        "bus False",
        "env []",
        "pids True",
    ], done
    assert not boxed.asked


async def test_a_command_does_not_reach_a_socket_without_a_file(boxed: Desk) -> None:
    """The display listens under such a name: whoever reaches it can press *Allow*."""
    import socket

    if not boxed.helper.box._scoped:
        pytest.skip("this kernel cannot close them, and none is open")
    name = f"\0puck-test-{os.getpid()}"
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(name)
        server.listen()
        code = f"import socket; socket.socket(socket.AF_UNIX).connect({name!r})"
        (boxed.home / "c.py").write_text(code)
        done = await boxed.call("shell", command=f"{sys.executable} c.py", cwd=str(boxed.home))
        assert "PermissionError" in done["body"]["stderr"], done
        with socket.socket(socket.AF_UNIX) as mine:
            mine.connect(name)  # the helper itself is not locked in


async def test_a_new_startup_file_does_not_stay(boxed: Desk) -> None:
    done = await boxed.call(
        "shell",
        command="printf x > .bash_pro''file; mkdir -p .config/auto''start",
        cwd=str(boxed.home),
    )
    assert "[Puck]" in done["body"]["stderr"]
    assert not (boxed.home / ".bash_profile").exists()
    assert not (boxed.home / ".config" / "autostart").exists()


async def test_a_box_that_lets_something_through_counts_as_none(tmp_path: Path) -> None:
    box = Box(Closed(), tmp_path)
    if box.program is None:
        pytest.skip("no bubblewrap")
    box.wrap = lambda argv, cwd=None: argv  # type: ignore[method-assign]
    if os.path.exists("/run/user"):
        box.wrap = lambda argv, cwd=None: ["/bin/false"]  # type: ignore[method-assign]
    assert box.works() is False or not os.path.exists("/run/user")


# ---------------------------------------------------------------------- the program
def test_no_model_code_is_loaded() -> None:
    code = "import sys, nanomuse.helper.__main__\nprint('\\n'.join(sorted(sys.modules)))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    loaded = set(done.stdout.split())
    outside = {m.split(".")[0] for m in loaded} & {
        "openai", "anthropic", "fastapi", "uvicorn", "mcp", "httpx", "playwright", "typer",
        "starlette", "tiktoken", "PIL",
    }  # fmt: skip
    ours = {
        m
        for m in loaded
        if m.startswith(("nanomuse.llm", "nanomuse.agent", "nanomuse.server", "nanomuse.sentinel"))
        or m in ("nanomuse.app", "nanomuse.memory", "nanomuse.tools.browser")
    }
    assert outside == set() and ours == set()


def test_the_program_ends_with_its_input(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "nanomuse.helper"], input=b"", capture_output=True, timeout=30
    )
    assert done.returncode == 0 and done.stdout == b""
    start = {
        "type": "start", "hub": "ws://127.0.0.1:9/v1/hub", "key": "SECRET-KEY", "device": "d",
        "server": "s", "name": "n", "folder": str(tmp_path / "h"),
    }  # fmt: skip
    done = subprocess.run(
        [sys.executable, "-m", "nanomuse.helper"],
        input=json.dumps(start).encode() + b"\n",
        capture_output=True,
        timeout=30,
    )
    assert done.returncode == 0
    assert json.loads(done.stdout.splitlines()[0]) == {
        "type": "level",
        "level": "cautious",
        "wanted": "cautious",
    }
    assert b"SECRET-KEY" not in done.stdout + done.stderr


def test_kinds_a_yes_covers() -> None:
    step = judge("cautious", "file.put", {"path": "~/x", "data": ""}, Closed(), boxed=False)
    assert step.about("t") == ("t", Kind.CHANGE.value) and step.about("") is None
    with pytest.raises(ActionError):
        judge("cautious", "shell", {"command": " "}, Closed(), boxed=False)


async def test_a_command_confirmed_with_the_pin_is_not_asked_about_again(tmp_path: Path) -> None:
    """The yes in the app's own window is the yes here too: for that command, once, not for long."""
    desk = Desk(tmp_path)
    desk.says = False
    now = [100.0]
    desk.helper.questions.clock = lambda: now[0]
    gone = desk.home / "gone.txt"
    agree = desk.helper.questions.agree
    here = {"command": f"rm {gone.name}", "cwd": str(desk.home)}

    async def runs(**args: Any) -> bool:
        gone.write_text("x")
        await desk.call("shell", **args)
        return not gone.exists()

    agree(here["command"], here["cwd"], True)
    assert await runs(**here) and desk.asked == []
    assert not await runs(**here) and len(desk.asked) == 1
    agree(here["command"], here["cwd"], True)
    assert not await runs(**{**here, "command": f"rm -f {gone.name}"})
    assert not await runs(command=here["command"])  # in another folder
    agree(here["command"], here["cwd"], False)
    assert not await runs(**here)
    agree(here["command"], here["cwd"], True)
    now[0] += questions_module.AGREED_S + 1
    assert not await runs(**here)
    # no earlier yes outlives a more careful level
    agree(here["command"], here["cwd"], True)
    desk.helper.questions.forget()
    assert not await runs(**here)
