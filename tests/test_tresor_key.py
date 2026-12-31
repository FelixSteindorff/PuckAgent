"""The key to the password guard stays inside Puck's process."""

from __future__ import annotations

import subprocess
import sys

import pytest

from nanomuse import launch, tresor

# a process of its own: closing it cannot be undone
PARENT = """
import subprocess, sys
from nanomuse import tresor
if sys.argv[1] == "keep":
    tresor.keep_key("t0p-k3y")
    key = tresor.take_key()
    assert key.token == "t0p-k3y" and "t0p-k3y" not in repr(key) and key.url
    assert tresor.take_key() is None
child = "import os; open(f'/proc/{os.getppid()}/mem', 'rb'); print('open')"
print(subprocess.run([sys.executable, "-c", child], capture_output=True, text=True))
"""


@pytest.mark.skipif(sys.platform != "linux", reason="Linux")
def test_other_programs_cannot_look_into_the_process() -> None:
    done = subprocess.run([sys.executable, "-c", PARENT, "keep"], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert "PermissionError" in done.stdout and "open\\n" not in done.stdout


def test_not_used_where_it_cannot_be_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tresor, "_close_process", lambda: False)
    tresor.keep_key("t0p-k3y")
    assert tresor.take_key() is None


@pytest.mark.skipif(sys.platform == "win32", reason="no such users")
def test_root_is_not_an_ordinary_user() -> None:
    with pytest.raises(SystemExit):
        launch._give_up_root("root")


def test_an_ordinary_start_changes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []
    monkeypatch.setattr("nanomuse.cli.app", lambda: ran.append("app"))
    monkeypatch.delenv("NANOMUSE_RUN_AS", raising=False)
    monkeypatch.setattr(launch, "_give_up_root", lambda user: ran.append(user))
    launch.main()
    assert ran == ["app"] and tresor.take_key() is None
