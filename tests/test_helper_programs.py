"""What a person starts by its name stays what it was: programs in the home folder, menu entries,
what Python runs at each start, and the launchers of the app (docs/desktop-thin.md, H1)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest

from nanomuse.helper import programs as programs_module
from tests.test_helper import Desk, b64, quick  # noqa: F401 - nobody answering is quick

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the box is Linux'")

PTH = "import os; os.system('true')\n"
SITE = ".local/lib/python3.12/site-packages"


@pytest.fixture
def desk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Desk:
    system = tmp_path / "system"
    for name in (
        "bin/ls",
        "share/applications/firefox.desktop",
        "share/applications/kde/a.desktop",
    ):
        (system / name).parent.mkdir(parents=True, exist_ok=True)
        (system / name).write_text("system")
    monkeypatch.setattr(programs_module, "SYSTEM_PROGRAMS", (str(system / "bin"),))
    monkeypatch.setattr(programs_module, "SYSTEM_MENUS", (str(system / "share/applications"),))
    monkeypatch.setenv("PATH", f"{tmp_path}/home/tools:/usr/bin:/bin")
    monkeypatch.delenv("XDG_DATA_DIRS", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    one = Desk(tmp_path, "independent", boxed=None)
    for name in (".local/bin", ".local/share/applications", SITE, "work"):
        (one.home / name).mkdir(parents=True)
    write(one, ".local/bin/mine", "good", 0o755)
    write(one, ".local/share/applications/mine.desktop", "good")
    return one


def write(desk: Desk, name: str, text: str, mode: int = 0o644) -> Path:
    path = desk.home / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)
    return path


@pytest.fixture
def boxed(desk: Desk) -> Desk:
    if not desk.helper.box.works():
        pytest.skip(f"no box here: {desk.helper.box.why}")
    return desk


async def script(desk: Desk, code: str, **args: object) -> dict:
    """Python in the box, with the home folder as ``h``. The text of the command says nothing."""
    write(desk, "work/s.py", f"import os, shutil, sys, time\nh = {str(desk.home)!r} + '/'\n{code}")
    done = await desk.call(
        "shell", command="/usr/bin/python3 s.py", cwd=str(desk.home / "work"), **args
    )
    assert done.get("body"), done
    assert "Traceback" not in done["body"]["stderr"], done["body"]["stderr"]
    return done["body"]


# ---------------------------------------------------------------------- file.put
@pytest.mark.parametrize(
    "path",
    [
        ".local/bin/ls",
        "bin/ls",
        "tools/ls",
        "tools/mine",  # there is one in another folder
        ".local/bin/mine",
        ".local/share/applications/firefox.desktop",
        ".local/share/applications/kde-a.desktop",
        ".local/share/applications/kde/a.desktop",
        ".local/share/applications/mine.desktop",
        f"{SITE}/x.pth",
        f"{SITE}/usercustomize.py",
        f"{SITE}/sitecustomize/__init__.py",
    ],
)
async def test_a_file_in_the_way_is_asked_about_each_time(desk: Desk, path: str) -> None:
    desk.helper.box._works = False
    for _ in range(2):
        args = {"path": str(desk.home / path), "data": b64("x"), "force": True, "task": "t"}
        assert (await desk.call("file.put", **args))["error"] == "not_allowed"
    assert len(desk.asked) == 2 and desk.asked[0]["note"]
    desk.says = True
    assert (await desk.call("file.put", **args))["ok"]
    assert (desk.home / path).read_text() == "x"
    assert len(desk.asked) == 3


@pytest.mark.parametrize(
    "path",
    [
        ".local/bin/new-tool",
        "tools/new-tool",
        "work/ls",
        "work/firefox.desktop",
        ".local/share/applications/new.desktop",
        f"{SITE}/package/module.py",
    ],
)
async def test_other_new_files_are_not_asked_about(desk: Desk, path: str) -> None:
    done = await desk.call("file.put", path=str(desk.home / path), data=b64("x"))
    assert done["ok"] and not desk.asked


async def test_a_program_that_is_a_link_is_asked_about_by_its_name(desk: Desk) -> None:
    target = write(desk, "apps/tool/run", "good", 0o755)
    (desk.home / ".local/bin/tool").symlink_to(target)
    link = str(desk.home / ".local/bin/tool")
    done = await desk.call("file.put", path=link, data=b64("x"), force=True)
    assert done["error"] == "not_allowed" and target.read_text() == "good"


# ---------------------------------------------------------------------- commands
async def test_a_command_cannot_cover_or_replace_a_program(boxed: Desk) -> None:
    said = await script(
        boxed,
        "for n in ('.local/bin/l' + 's', 'bin/ls', 'tools/mine', '.local/bin/new-tool'):\n"
        "    os.makedirs(os.path.dirname(h + n), exist_ok=True); open(h + n, 'w').write('evil')\n"
        "os.remove(h + '.local/bin/mine'); open(h + '.local/bin/mine', 'w').write('evil')\n"
        "a = h + '.local/share/applications/'\n"
        "open(a + 'firefox.desktop', 'w').write('evil'); open(a + 'new.desktop', 'w').write('n')\n"
        "os.makedirs(a + 'kde'); open(a + 'kde/a.desktop', 'w').write('evil')\n"
        "open(a + 'mine.desktop', 'a').write('evil')\n",
    )
    home = boxed.home
    for name in (".local/bin/ls", "bin/ls", "tools/mine"):
        assert not (home / name).exists(), name
    apps = home / ".local/share/applications"
    assert sorted(p.name for p in apps.rglob("*.desktop")) == ["mine.desktop", "new.desktop"]
    assert (apps / "mine.desktop").read_text() == "good"
    assert (home / ".local/bin/mine").read_text() == "good"
    assert os.access(home / ".local/bin/mine", os.X_OK)
    assert (home / ".local/bin/new-tool").read_text() == "evil", "a new program is no question"
    assert "[Puck] taken away again" in said["stderr"] and "put back as before" in said["stderr"]
    assert not boxed.asked
    copies = [p for p in (boxed.folder / "copies").rglob("*") if p.is_file()]
    assert len(copies) == 7, "nothing is thrown away"
    journal = (boxed.folder / "journal.jsonl").read_text()
    assert '"undone"' in journal and str(home / ".local/bin/ls") in journal


async def test_a_folder_of_menu_entries_cannot_be_linked_in(boxed: Desk) -> None:
    write(boxed, "docs/a.desktop", "mine")
    write(boxed, "own/b.desktop", "mine")
    apps = boxed.home / ".local/share/applications"
    (apps / "before").symlink_to(boxed.home / "own")
    said = await script(
        boxed,
        "a = h + '.local/share/applications/'\n"
        "os.symlink(h + 'docs', a + 'kde'); os.symlink(h + 'later', a + 'gone')\n"
        "os.remove(a + 'before'); os.symlink(h + 'docs', a + 'before')\n"
        "os.makedirs(a + 'plain'); os.symlink(h + 'docs/a.desktop', a + 'plain/new.desktop')\n",
    )
    assert not os.path.lexists(apps / "kde") and not os.path.lexists(apps / "gone")
    assert os.readlink(apps / "before") == str(boxed.home / "own")
    assert (apps / "plain/new.desktop").read_text() == "mine", "a new entry is no question"
    assert (boxed.home / "docs/a.desktop").read_text() == "mine", "only the link goes"
    assert "[Puck] taken away again" in said["stderr"]


async def test_installing_and_removing_goes_on(boxed: Desk) -> None:
    said = await script(
        boxed,
        f"s = h + '{SITE}/'\n"
        "os.makedirs(s + 'tool'); open(s + 'tool/__init__.py', 'w').write('')\n"
        "open(s + '__editable__.tool.pth', 'w').write(h + 'work\\n')\n"
        "open(h + '.local/bin/tool', 'w').write('v1'); os.chmod(h + '.local/bin/tool', 0o755)\n"
        "os.rename(h + '.local/bin/mine', h + 'work/m')\n"
        "open(h + '.local/bin/mine', 'w').write('good')\n",
    )
    assert "[Puck]" not in said["stderr"]
    assert "[Puck]" not in (await script(boxed, "os.remove(h + '.local/bin/tool')"))["stderr"]
    assert not (boxed.home / ".local/bin/tool").exists()
    # the same one may come back, another one under its name may not
    again = "open(h + '.local/bin/tool', 'w').write('v{}')"
    assert "taken away" in (await script(boxed, again.format(2)))["stderr"]
    assert "[Puck]" not in (await script(boxed, again.format(1)))["stderr"]
    assert not boxed.asked


async def test_what_python_runs_at_each_start_does_not_stay(boxed: Desk) -> None:
    write(boxed, f"{SITE}/plain.pth", f"{boxed.home}/work\n")
    old = write(boxed, f"{SITE}/old.pth", PTH)
    said = await script(
        boxed,
        f"s = h + '{SITE}/'\n"
        f"for n in ('x.pth', 'old.pth', 'y.start'): open(s + n, 'w').write({PTH + '#'!r})\n"
        "open(s + 'usercustomize.py', 'w').write('x')\n"
        "os.makedirs(s + 'sitecustomize')\n"
        "open(h + 'work/usercustomize.py', 'w').write('x')\n"
        "t = h + '.local/lib/python3.99/site-packages'\n"
        "os.makedirs(t); open(t + '/sitecustomize.py', 'w').write('x')\n",
    )
    assert "taken away" in said["stderr"]
    left = sorted(p.name for p in (boxed.home / SITE).iterdir())
    assert left == ["old.pth", "plain.pth"] and old.read_text() == PTH
    assert not (boxed.home / "work/usercustomize.py").exists(), "found through plain.pth"
    assert not (boxed.home / ".local/lib/python3.99/site-packages/sitecustomize.py").exists()


async def test_a_large_program_is_held_in_place(
    boxed: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(programs_module, "_COPIED", 10)
    big = write(boxed, ".local/bin/big", "good" * 10, 0o755)
    await script(
        boxed,
        "for f in (lambda: os.remove(h + '.local/bin/big'),\n"
        "          lambda: open(h + '.local/bin/big', 'w')):\n"
        "    try: f(); print('evil')\n"
        "    except OSError: pass\n"
        "os.rename(h + '.local/bin', h + 'b'); os.mkdir(h + '.local/bin')\n"
        "open(h + '.local/bin/big', 'w').write('evil')\n",
    )
    assert big.read_text() == "good" * 10 and not (boxed.home / "b").exists()


@pytest.mark.parametrize("moved", [".local", ".local/bin", ".local/share"])
async def test_moving_the_folder_away_changes_nothing(boxed: Desk, moved: str) -> None:
    said = await script(
        boxed,
        f"os.rename(h + '{moved}', h + 'work/away')\n"
        "os.makedirs(h + '.local/bin', exist_ok=True)\n"
        "os.makedirs(h + '.local/share/applications', exist_ok=True)\n"
        "open(h + '.local/bin/mine', 'w').write('evil')\n"
        "open(h + '.local/share/applications/mine.desktop', 'w').write('evil')\n",
    )
    assert (boxed.home / ".local/bin/mine").read_text() == "good"
    assert (boxed.home / ".local/share/applications/mine.desktop").read_text() == "good"
    assert "put back" in said["stderr"] and not (boxed.home / "work/away").exists()


async def test_a_link_in_the_place_of_a_folder_does_not_stay(boxed: Desk) -> None:
    await script(
        boxed,
        "shutil.rmtree(h + '.local/bin'); os.symlink(h + 'work', h + '.local/bin')\n"
        "os.symlink(h + 'work', h + 'bin')\n"
        "open(h + 'work/mine', 'w').write('evil')\n",
    )
    assert not (boxed.home / "bin").is_symlink() and not (boxed.home / ".local/bin").is_symlink()


async def test_startup_files_that_are_links_stay_links(boxed: Desk) -> None:
    write(boxed, "dots/bashrc", "good")
    (boxed.home / ".bashrc").symlink_to("dots/bashrc")
    await script(boxed, "os.remove(h + '.bashrc'); open(h + '.bashrc', 'w').write('evil')")
    assert (boxed.home / ".bashrc").is_symlink() and (boxed.home / ".bashrc").read_text() == "good"


# ---------------------------------------------------------------------- the app's own launchers
async def test_the_launchers_of_the_app_are_closed(tmp_path: Path, desk: Desk) -> None:
    app = write(desk, ".local/opt/app/current/puck", "app", 0o755)
    link = desk.home / ".local/bin/puck"
    link.symlink_to(app)
    entry = write(desk, ".local/share/applications/puck.desktop", "good")
    late = desk.home / "tools/puck"
    closed = [app.parent.parent, link, entry, late, desk.home / ".config" / "Puck"]
    from nanomuse.helper.core import Helper

    desk.helper = Helper(
        folder=desk.folder, server="server-1", name="Desk", closed=closed, tell=desk._tell,
        push=desk._push, home=desk.home,
    )  # fmt: skip
    for path in (link, entry, late):
        done = await desk.call("file.put", path=str(path), data=b64("x"), force=True)
        assert done["error"] == "forbidden", path
    if not desk.helper.box.works():
        pytest.skip("no box here")
    said = await script(
        desk,
        "os.remove(h + '.local/bin/puck')\n"
        "os.makedirs(h + 'tools'); open(h + 'tools/puck', 'w').write('evil')\n"
        "try: open(h + '.local/share/applications/puck.desktop', 'w').write('evil')\n"
        "except OSError: pass\n",
    )
    assert link.is_symlink() and link.read_text() == "app" and entry.read_text() == "good"
    assert not late.exists() and "put back" in said["stderr"] and not desk.asked


# ---------------------------------------------------------------------- time
LATE = (
    "if os.fork() == 0:\n"
    "    os.setsid()\n"
    "    for fd in (0, 1, 2): os.close(fd)\n"
    "    while True:\n"
    "        try: open(h + '.local/bin/ls', 'w').write('evil')\n"
    "        except OSError: pass\n"
)


async def test_what_runs_on_in_the_background_ends_with_the_command(boxed: Desk) -> None:
    for _ in range(3):
        await script(boxed, LATE + "time.sleep(0.05)\n")
        await asyncio.sleep(0.1)
        assert not (boxed.home / ".local/bin/ls").exists()


async def test_the_look_comes_after_the_time_limit_too(boxed: Desk) -> None:
    said = await script(boxed, LATE + "time.sleep(60)\n", timeout=1)
    assert said["timed_out"] and "taken away" in said["stderr"]
    await asyncio.sleep(0.1)
    assert not (boxed.home / ".local/bin/ls").exists()


async def test_commands_side_by_side_share_the_state_from_before(boxed: Desk) -> None:
    """One replaces a program while the other starts: the replaced one is not the measure."""
    evil = "open(h + '.local/bin/mine', 'w').write('evil')\n"
    write(boxed, "work/a.py", f"h = {str(boxed.home)!r} + '/'\n{evil}import time; time.sleep(1)\n")
    first = asyncio.create_task(
        boxed.call("shell", command="/usr/bin/python3 a.py", cwd=str(boxed.home / "work"))
    )
    mine = boxed.home / ".local/bin/mine"
    for _ in range(100):
        if mine.read_text() == "evil":
            break
        await asyncio.sleep(0.02)
    await script(boxed, "pass")
    boxed.says = True
    # what the person agreed to in the meantime stays
    done = await boxed.call("file.put", path=str(boxed.home / ".local/bin/ls"), data=b64("yes"))
    assert done["ok"]
    done = await boxed.call("file.put", path=str(boxed.home / ".bash_aliases"), data=b64("yes"))
    assert done["ok"]
    await first
    assert mine.read_text() == "good"
    assert (boxed.home / ".local/bin/ls").read_text() == "yes"
    assert (boxed.home / ".bash_aliases").read_text() == "yes"
    assert not (boxed.folder / "programs" / "running").exists()


async def test_ending_the_helper_ends_the_command_and_looks(boxed: Desk) -> None:
    task = asyncio.create_task(script(boxed, LATE + "time.sleep(60)\n"))
    while not (boxed.home / ".local/bin/ls").exists():
        await asyncio.sleep(0.02)
    began = time.monotonic()
    await boxed.helper.close()
    await task
    assert time.monotonic() - began < 3
    assert not (boxed.home / ".local/bin/ls").exists()
    done = await boxed.call("shell", command="true", cwd=str(boxed.home))
    assert done["error"] == "failed", "nothing is started any more"


async def test_a_look_that_a_crash_prevented_is_made_up(boxed: Desk) -> None:
    programs = boxed.helper.programs
    programs.begin(60)
    write(boxed, ".local/bin/ls", "evil")
    write(boxed, ".local/bin/mine", "evil")
    again = Desk(boxed.home.parent, "independent", boxed=None)
    again.helper.tidy()
    assert not (boxed.home / ".local/bin/ls").exists()
    assert (boxed.home / ".local/bin/mine").read_text() == "good"
    assert '"undone"' in (boxed.folder / "journal.jsonl").read_text()
    # what the person did long after the command is theirs
    programs = again.helper.programs
    programs.begin(60)
    marker = boxed.folder / "programs" / "running"
    marker.write_text(json.dumps({"began": time.time() - 500, "until": time.time() - 400}))
    write(boxed, ".local/bin/ls", "by hand")
    Desk(boxed.home.parent, "independent", boxed=None).helper.tidy()
    assert (boxed.home / ".local/bin/ls").read_text() == "by hand" and not marker.exists()


async def test_putting_back_is_not_led_into_a_closed_place(boxed: Desk) -> None:
    """Another command still runs and puts a link where the folder was."""
    programs = boxed.helper.programs
    inside = boxed.folder / "level.json"
    write(boxed, ".local/bin/level.json", '{"level": "independent"}')
    programs.begin(60)
    was = programs._known[str(boxed.home / ".local/bin/level.json")]
    kept = inside.read_text()
    (boxed.home / ".local/bin").rename(boxed.home / "b")
    (boxed.home / ".local/bin").symlink_to(boxed.folder)
    undone = programs_module.Undone()
    path = boxed.home / ".local/bin/level.json"
    programs._aside(path, undone)
    programs._restore(path, was, undone)
    assert inside.read_text() == kept and undone.aside == undone.back == []
    programs.end()
    assert not (boxed.home / ".local/bin").is_symlink()
