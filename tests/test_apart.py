"""Commands under a user of their own. The separation itself needs root and two users: that is
tests/image_apart_check.sh, in the real image. Here: what does not, and that outside the
container nothing changes."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from nanomuse import apart, fence
from nanomuse.hub import actions
from nanomuse.llm.vision import file_mime, image_data_url
from nanomuse.server.api import OpenFileResponse
from nanomuse.workspace import (
    browser_profile,
    open_checked,
    open_inside,
    private_dirs,
    read_inside,
    write_inside,
)

pytestmark = pytest.mark.skipif(
    not os.path.exists("/proc/self/fd"), reason="the container is Linux"
)


@pytest.fixture
def active(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """As in the container, with this user's own group as the shared one."""
    import grp

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(apart, "_on", True)
    monkeypatch.setattr(apart, "_profile", None)
    monkeypatch.setattr(apart, "_open", ())
    monkeypatch.setattr(apart, "GROUP", grp.getgrgid(os.getgid()).gr_name)
    return tmp_path


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_outside_the_container_nothing_changes(tmp_path: Path) -> None:
    assert not apart.on()
    assert apart.wrap(["ls", "-l"]) == ["ls", "-l"]
    data, work = tmp_path / "data", tmp_path / "work"
    data.mkdir(mode=0o755)
    assert apart.prepare(data, work, data / "skills") == []
    assert mode(data) == 0o755 and not work.exists()
    work.mkdir()
    assert browser_profile(work) == work / "browser-profile"
    assert not apart.closed(Path("/etc/passwd"))
    # a link the person made in the workspace is followed, as ever
    (work / "downloads").symlink_to(data)
    write_inside(work, work / "downloads/a", b"x")
    assert (data / "a").read_bytes() == b"x"


def test_an_installation_from_before_is_brought_along(active: Path) -> None:
    data, work = active / "data", active / "work"
    for folder in (data / "skills/mine", work / "browser-profile/Default", work / "sub"):
        folder.mkdir(parents=True)
    (work / "browser-profile/Default/Cookies").write_text("signed in")
    (work / "browser-profile/SingletonLock").symlink_to("gone-1")
    (data / "old.json").write_text("{}")
    (data / "old.json").chmod(0o644)
    (work / "sub/notes").write_text("mine")
    (work / "sub/notes").chmod(0o600)
    for _ in range(2):  # every start
        assert apart.prepare(data, work, data / "skills") == []
        assert mode(data) == 0o710 and mode(data / "old.json") == 0o640
        assert mode(work) & 0o2070 == 0o2070 and mode(work / "sub/notes") == 0o660
        assert mode(data / "skills/mine") & 0o077 == 0o050
        profile = browser_profile(work)
        assert profile == (data / "browser-profile").resolve() and mode(profile) == 0o700
        assert (profile / "Default/Cookies").read_text() == "signed in"
        assert not (work / "browser-profile").exists()
    # one that turns up in the workspace later is a command's work: it is not taken over
    (work / "browser-profile").mkdir()
    (work / "browser-profile/planted").write_text("x")
    apart.prepare(data, work, data / "skills")
    assert not (browser_profile(work) / "planted").exists()
    assert (work / "browser-profile").resolve() in private_dirs(work)


def test_puck_follows_no_link_a_command_left(active: Path) -> None:
    work, own = active / "work", active / "data"
    work.mkdir()
    own.mkdir()
    (own / "key").write_text("secret")
    (work / "folder").symlink_to(own)
    (work / "link").symlink_to(own / "key")
    os.mkfifo(work / "pipe")
    for path in ("folder/key", "folder/new", "link", "pipe"):
        with pytest.raises(OSError):
            write_inside(work, work / path, b"planted")
        with pytest.raises(OSError):
            read_inside(work, work / path)
    for path in (own / "key", work / "../data/key", work):
        with pytest.raises((PermissionError, ValueError)):
            open_inside(work, path)
    assert (own / "key").read_text() == "secret" and not (own / "new").exists()
    write_inside(work, work / "a/b", b"longer")
    write_inside(work, work / "a/b", b"short")
    assert read_inside(work, work / "a/b") == b"short"
    with pytest.raises(FileExistsError):
        open_inside(work, work / "a/b", "x")


def test_a_file_that_becomes_a_link_after_the_check(active: Path, monkeypatch) -> None:  # noqa: ANN001
    """The web app and the model's pictures: looked at, then opened. In between a command puts
    a link to one of Puck's files there."""
    work, own = active / "work", active / "data"
    (work / "in").mkdir(parents=True)
    own.mkdir()
    Image.new("RGB", (4, 4)).save(own / "a.png")
    assert image_data_url(str(own / "a.png"))
    (work / "in/a.png").write_bytes(b"0123456789")

    app = FastAPI()

    @app.get("/file")
    def get_file() -> OpenFileResponse:
        file = open_checked(work / "in/a.png")
        (work / "in/a.png").unlink()
        (work / "in/a.png").symlink_to(own / "a.png")
        return OpenFileResponse(file, media_type="image/png")

    before = len(os.listdir("/proc/self/fd"))
    client = TestClient(app)
    answer = client.get("/file", headers={"Range": "bytes=0-3"})
    assert (answer.status_code, answer.content) == (206, b"0123")
    with pytest.raises(OSError):
        open_checked(work / "in/a.png")
    assert file_mime(work / "in/a.png") == "application/octet-stream"
    assert image_data_url(str(work / "in/a.png")) is None
    # a folder on the way
    (work / "in/a.png").unlink()
    (work / "in").rmdir()
    (work / "in").symlink_to(own)
    assert image_data_url(str(work / "in/a.png")) is None
    assert file_mime(work / "in/a.png") == "application/octet-stream"
    assert len(os.listdir("/proc/self/fd")) == before


def test_other_devices_get_none_of_pucks_own_files(active: Path) -> None:
    data, work = active / "data", active / "work"
    apart.prepare(data, work, data / "skills")
    (data / "vault.key").write_text("k")
    (work / "note").write_text("n")
    monkey = apart._open
    apart._open = (work.resolve(),)  # /tmp is open in the container, and holds this test
    try:
        for call in (actions.file_get, actions.files, lambda p: actions.file_put(p, "", True)):
            with pytest.raises(actions.ActionError) as refused:
                call(str(data / "vault.key"))
            assert refused.value.code == "forbidden"
        assert actions.file_get(str(work / "note"))["data"]
    finally:
        apart._open = monkey


def test_the_stand_in_comes_before_the_command(active: Path) -> None:
    argv = apart.wrap(["sh", "-c", "x"], share=active)
    assert argv[1:4] == ["-I", "-S", "-B"] and argv[-4:] == ["--", "sh", "-c", "x"]
    assert argv[argv.index("--share") + 1] == str(active)


def test_a_command_without_the_network_is_asked_for_only_where_it_can_be_had(
    active: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nanomuse.config import SandboxSettings
    from nanomuse.sandbox import Sandbox
    from nanomuse.tools.shell import Shell

    box = Sandbox(SandboxSettings(mode="off"), workspace=active)
    shell = Shell(workspace=active, sandbox=box)
    assert "--offline" not in apart.wrap(["ls"], network=False)
    assert shell.assess({"command": "ls"}).egress, "as before where the rules are not set"
    assert "without it" not in box.describe()

    monkeypatch.setattr(apart, "_offline", True)
    monkeypatch.setattr("nanomuse.fence._state", fence.Fence("on"))
    argv = apart.wrap(["ls"], share=active, network=False)
    assert argv[argv.index("run") + 1 :] == ["--offline", "--share", str(active), "--", "ls"]
    assert "--offline" not in apart.wrap(["ls"])
    assert not shell.assess({"command": "ls"}).egress
    assert shell.assess({"command": "ls", "network": True}).egress
    assert shell.assess({"command": "curl x"}).egress
    assert "any other runs without it" in box.describe()
