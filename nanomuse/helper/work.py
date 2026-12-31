"""Carrying a judged step out. What is worked on is the path the judgement was about: a link put
in its place while the person was thinking is noticed and not followed."""

from __future__ import annotations

import base64
import binascii
import mimetypes
import os
import shutil
import stat
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import IO, Any

from nanomuse.helper.box import SYSTEM_PATH, Box
from nanomuse.helper.programs import Programs, Undone
from nanomuse.helper.rules import Step
from nanomuse.hub import actions
from nanomuse.hub.actions import FILE_LIMIT, SHELL_TIMEOUT_MAX, ActionError, number_arg
from nanomuse.private import keep_private
from nanomuse.workspace import FOLDER, NO_LINK

#: how long a copy of a replaced file is kept
COPIES_DAYS = 30
_MOVED = "the place changed while the question was open; ask again"


def _where(fd: int) -> str | None:
    """The real path of what is open, where the system says it."""
    try:
        return os.readlink(f"/proc/self/fd/{fd}")
    except OSError:
        return None


def _open_exactly(path: Path) -> IO[bytes]:
    """Open an ordinary file for reading, and only the one at this very path."""
    if os.path.realpath(path) != str(path):
        raise ActionError("changed", _MOVED)
    # without waiting: a pipe put there would hold the helper up
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError as exc:
        raise ActionError("not_found", f"{path} does not exist") from exc
    except OSError as exc:
        raise ActionError("forbidden", f"{path} could not be read") from exc
    file = os.fdopen(fd, "rb")
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        file.close()
        raise ActionError("not_found", f"{path} is not a file")
    if _where(fd) not in (None, str(path)):
        file.close()
        raise ActionError("changed", _MOVED)
    return file


def get(path: Path) -> dict[str, Any]:
    with _open_exactly(path) as file:
        size = os.fstat(file.fileno()).st_size
        if size > FILE_LIMIT:
            raise ActionError(
                "too_large", f"{path.name} is {size} bytes; the limit over the hub is {FILE_LIMIT}"
            )
        data = file.read(FILE_LIMIT)
    return {
        "path": str(path),
        "name": path.name,
        "bytes": len(data),
        "mime": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
        "data": base64.b64encode(data).decode(),
    }


class Copies:
    """The files as they were before Puck replaced them, each below the time it happened and
    under the path it had: ``copies/2026-01-31_14-05-09_1a2b/home/ada/notes.txt``."""

    def __init__(self, folder: Path):
        self.folder = folder

    def keep(self, path: Path) -> Path:
        stamp = time.strftime("%Y-%m-%d_%H-%M-%S") + "_" + uuid.uuid4().hex[:4]
        parts = [p.strip(":\\/") for p in path.parts if p.strip(":\\/")]
        copy = self.folder.joinpath(stamp, *parts)
        with _open_exactly(path) as old:
            copy.parent.mkdir(parents=True, exist_ok=True)
            with open(copy, "xb") as new:
                keep_private(copy)
                shutil.copyfileobj(old, new)
                new.flush()
                os.fsync(new.fileno())
        return copy

    def tidy(self, days: int = COPIES_DAYS) -> None:
        """Copies past their time go. Only folders this class named are looked at."""
        last = time.time() - days * 86400
        try:
            stamps = [p for p in self.folder.iterdir() if p.is_dir() and not p.is_symlink()]
        except OSError:
            return
        for stamp in stamps:
            try:
                made = time.mktime(time.strptime(stamp.name[:19], "%Y-%m-%d_%H-%M-%S"))
            except (ValueError, OverflowError):
                continue
            if made < last:
                shutil.rmtree(stamp, ignore_errors=True)


def put(step: Step, args: dict[str, Any], copies: Copies, programs: Programs) -> dict[str, Any]:
    path = step.path
    assert path is not None
    raw = payload(args)
    there = os.path.lexists(path)
    if there != step.rule.copy_first:
        raise ActionError("changed", _MOVED)
    mode = None
    kept = None
    if there:
        mode = stat.S_IMODE(os.stat(path).st_mode)
        try:
            kept = copies.keep(path)
        except OSError as exc:
            raise ActionError(
                "no_copy", f"no copy of {path.name} could be made, so it was not replaced: {exc}"
            ) from exc
    try:
        with programs.writing():
            path.parent.mkdir(parents=True, exist_ok=True)
            _replace(path, raw, mode)
            programs.accept(path)
    except OSError as exc:
        raise ActionError("forbidden", f"{path} could not be written: {exc.strerror}") from exc
    out: dict[str, Any] = {"path": str(path), "bytes": len(raw)}
    if kept is not None:
        out["copy"] = str(kept)
    return out


def payload(args: dict[str, Any]) -> bytes:
    try:
        raw = base64.b64decode(str(args.get("data") or ""), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ActionError("bad_data", f"invalid base64 payload: {exc}") from None
    if len(raw) > FILE_LIMIT:
        raise ActionError(
            "too_large", f"the file is {len(raw)} bytes; the limit over the hub is {FILE_LIMIT}"
        )
    return raw


def _replace(path: Path, raw: bytes, mode: int | None) -> None:
    """Write beside the file and put it in its place in one step, inside the very folder the
    judgement was about."""
    if os.path.realpath(path.parent) != str(path.parent):
        raise ActionError("changed", _MOVED)
    name = f".{path.name[:80]}.{uuid.uuid4().hex[:8]}.puck-part"
    if os.open not in os.supports_dir_fd or os.rename not in os.supports_dir_fd:
        part = path.with_name(name)
        try:
            part.write_bytes(raw)
            os.replace(part, path)
        finally:
            part.unlink(missing_ok=True)
        return
    folder = os.open(path.parent, os.O_RDONLY | FOLDER | NO_LINK)
    try:
        if _where(folder) not in (None, str(path.parent)):
            raise ActionError("changed", _MOVED)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666, dir_fd=folder)
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(raw)
                file.flush()
                if mode is not None and sys.platform != "win32":
                    os.fchmod(file.fileno(), mode & 0o777)
            os.replace(name, path.name, src_dir_fd=folder, dst_dir_fd=folder)
        except BaseException:
            try:
                os.unlink(name, dir_fd=folder)
            except OSError:
                pass
            raise
    finally:
        os.close(folder)


def shell(step: Step, args: dict[str, Any], box: Box, programs: Programs) -> dict[str, Any]:
    cwd = step.path
    assert cwd is not None
    if os.path.realpath(cwd) != str(cwd):
        raise ActionError("changed", _MOVED)
    if not box.works():
        return actions.shell(step.text, str(cwd), args.get("timeout"))
    seconds = number_arg(args.get("timeout"), 120, 1.0, SHELL_TIMEOUT_MAX)
    try:
        held = programs.begin(seconds)
    except OSError as exc:
        raise ActionError("failed", f"nothing was started: {exc}") from exc
    undone = Undone()
    try:
        with box.life() as life:
            out = box.run(
                lambda: actions.shell(
                    step.text,
                    str(cwd),
                    seconds,
                    argv=box.wrap(["/bin/sh", "-c", step.text], cwd, held=held, life=life),
                    env=box.env(),
                    pass_fds=(life.fd,),
                )
            )
    except OSError as exc:
        raise ActionError("failed", f"the command was not started: {exc}") from exc
    finally:
        # everything the command started is over by now
        undone = programs.end()
    said = []
    if undone.aside:
        said.append(
            "taken away again, because it would run by itself or in place of another program: "
            + ", ".join(str(p) for p in undone.aside)
        )
    if undone.back:
        said.append("put back as before: " + ", ".join(str(p) for p in undone.back))
    if said:
        out["stderr"] += (
            f"\n[Puck] {'; '.join(said)}. Send such a file with file.put, so that the person is"
            " asked."
        )
        out["undone"] = [str(p) for p in dict.fromkeys(undone.aside + undone.back)]
    return out


def open_it(step: Step) -> dict[str, Any]:
    target = step.text
    if step.path is not None:
        if os.path.realpath(step.path) != str(step.path):
            raise ActionError("changed", _MOVED)
        target = step.path.as_uri()
    if sys.platform.startswith("linux"):
        program = shutil.which("xdg-open", path=SYSTEM_PATH)
        if program is None:
            raise ActionError("failed", "this computer has no xdg-open to open things with")
        # The program it starts stays open, so its end is not waited for.
        proc = subprocess.Popen(
            [program, target],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            ok = proc.wait(timeout=5) == 0
        except subprocess.TimeoutExpired:
            ok = True
        return {"ok": ok, "url": target}
    else:
        return actions.open_target(target)


__all__ = ["COPIES_DAYS", "Copies", "get", "open_it", "payload", "put", "shell"]
