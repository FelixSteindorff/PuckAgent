"""What becomes of one step on this computer: done, asked about or refused.

The table is :func:`nanomuse.permissions.on_computer`, the same one the server reads. What is
added here is what only this computer can know: where a path really leads, whether a file is
there already, which places belong to Puck's own app, and what starts by itself at the next
sign-in.
"""

from __future__ import annotations

import mimetypes
import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from nanomuse.hub.actions import ActionError, expand
from nanomuse.permissions import Kind, Rule, is_secret_place, on_computer

#: what this device announces in ``hello``. No ``task``, no chat, no screen: nothing here thinks.
ACTIONS = ("info", "shell", "files", "file.get", "file.put", "open", "notify", "level")

#: the longest text a question can show whole; what is longer cannot be agreed to
SHOWN_WHOLE = 8000


class Closed:
    """The places no level and no question opens: stores of passwords and keys, and the app's own
    folders, where the helper's rules and its key lie. A path has to be the real one."""

    def __init__(self, places: Iterable[Path | str] = ()):
        given = [Path(p) for p in places if str(p)]
        self.places = sorted({Path(os.path.realpath(p)) for p in given})
        # a launcher may be a link into the app's folder: its own name counts too
        spelled = {Path(os.path.realpath(p.parent)) / p.name for p in given}
        self._known = [os.path.normcase(str(p)) for p in sorted({*self.places, *spelled})]

    def own(self, path: Path | str) -> bool:
        """Whether a path is one of the app's own places or lies in one."""
        here = os.path.normcase(str(path))
        return any(here == p or here.startswith(p.rstrip(os.sep) + os.sep) for p in self._known)

    def holds(self, path: Path | str) -> bool:
        return is_secret_place(str(path)) or self.own(path)


@dataclass(frozen=True)
class Step:
    """One judged step, as the question and the work need it."""

    action: str
    rule: Rule
    #: the real path the step is about, with links followed; what is worked on is this one
    path: Path | None = None
    #: the command, the address
    text: str = ""
    #: why it is refused, or an extra word for the question:
    #: closed | startup | covers | unboxed
    why: str = ""

    def about(self, task: str) -> tuple[str, str] | None:
        """What a yes to this step counts for as well, or None for this one step only."""
        return (task, self.rule.kind.value) if task and not self.rule.once else None


# ---------------------------------------------------------------------- what starts by itself
#: below the home folder: read or started at a sign-in, by a shell, or by a schedule. A file put
#: there runs later without anybody asking, so it is asked about every time.
STARTUP_FILES = (
    ".bashrc", ".bash_profile", ".bash_login", ".bash_logout", ".bash_aliases", ".profile",
    ".zshrc", ".zshenv", ".zprofile", ".zlogin", ".zlogout", ".kshrc", ".cshrc", ".tcshrc",
    ".login", ".xprofile", ".xsession", ".xsessionrc", ".xinitrc", ".pam_environment",
    ".gitconfig", ".envrc", ".config/git/config", ".config/fish/config.fish",
)  # fmt: skip
STARTUP_FOLDERS = (
    ".bashrc.d", ".config/autostart", ".config/autostart-scripts", ".config/systemd",
    ".config/environment.d", ".config/plasma-workspace", ".config/fish/conf.d",
    ".local/share/systemd", ".local/share/dbus-1", "Library/LaunchAgents",
    "Library/LaunchDaemons",
)  # fmt: skip
_STARTUP_ANYWHERE = re.compile(
    r"/(?:\.git/(?:hooks/.+|config)|\.envrc|cron(?:tabs|\.\w+)/.+"
    r"|start menu/programs/startup/.+|(?:microsoft\.)?(?:power)?shell_profile\.ps1"
    r"|profile\.ps1|library/launch(?:agents|daemons)/.+"
    # read by Python at each start
    r"|(?:site|dist)-packages/[^/]+\.(?:pth|start)"
    r"|(?:user|site)customize(?:\.[^/]+|/__init__\.[^/]+))$",
    re.IGNORECASE,
)


def startup_places(home: Path) -> list[Path]:
    return [home / name for name in (*STARTUP_FILES, *STARTUP_FOLDERS)]


def starts_by_itself(path: Path, home: Path) -> bool:
    real = Path(os.path.realpath(home))
    for place in startup_places(real):
        # the place itself may be a link into a folder of dotfiles
        for spot in {place, Path(os.path.realpath(place))}:
            if path == spot or spot in path.parents:
                return True
    return bool(_STARTUP_ANYWHERE.search(str(path).replace("\\", "/")))


# ---------------------------------------------------------------------- paths in a command
_URL = re.compile(r"\b(?:https?|ftp|ssh|git)://\S+", re.IGNORECASE)
_WORD = re.compile(r"[^\s\"'`;|&<>()=,]+")


def closed_in(command: str, cwd: Path, closed: Closed) -> bool:
    """Whether a command names a closed place. It sees what is written there and no more; that a
    command cannot reach such a place in another way is the work of :mod:`nanomuse.helper.box`,
    and where there is no box, every command is asked about."""
    text = _URL.sub(" ", command.replace("\\\n", "").replace("\\ ", "\0"))
    for word in _WORD.findall(text):
        for part in {word, *word.split(":")}:
            part = part.replace("\0", " ").replace("\\", "/" if os.name == "nt" else "")
            if not part:
                continue
            named = os.path.expandvars(os.path.expanduser(part))
            path = os.path.join(cwd, named)
            looks = "/" in named or named.startswith(".")
            if (looks or os.path.lexists(path)) and closed.holds(os.path.realpath(path)):
                return True
    return False


# ---------------------------------------------------------------------- what is only looked at
#: opened in the program for it, these show something and start nothing
_DOCUMENTS = frozenset(
    ".pdf .txt .md .log .csv .rtf .odt .ods .odp .docx .xlsx .pptx .epub".split()
)


def only_shown(path: Path) -> bool:
    if path.is_dir():
        # a folder that is a program on a Mac
        return path.suffix.lower() not in (".app", ".workflow", ".prefpane", ".pkg")
    if path.suffix.lower() in _DOCUMENTS:
        return True
    kind = mimetypes.guess_type(path.name)[0] or ""
    return kind.startswith(("image/", "audio/", "video/")) and kind != "image/svg+xml"


def _address(url: str) -> Path | str:
    """An address that is opened: a path on this computer, or the address itself."""
    parts = urlsplit(url)
    if parts.scheme.lower() == "file":
        if parts.netloc not in ("", "localhost"):
            raise ActionError("bad_args", "a file on another machine is not opened here")
        path = unquote(parts.path)
        return expand(path.lstrip("/") if os.name == "nt" else path)
    # one letter before the colon is a drive on Windows
    if len(parts.scheme) > 1 and ("://" in url or not os.path.lexists(os.path.expanduser(url))):
        return url
    return expand(url)


# ---------------------------------------------------------------------- the judgement
def judge(
    level: str,
    action: str,
    args: dict[str, Any],
    closed: Closed,
    *,
    boxed: bool,
    home: Path | None = None,
    in_the_way: Callable[[Path], bool] = lambda path: False,
) -> Step:
    """The rule for one call. :class:`ActionError` for a call that makes no sense.
    ``in_the_way`` says whether a file at a path covers or replaces a program
    (:mod:`nanomuse.helper.programs`)."""
    home = home or Path.home()
    if action in ("info", "notify", "level"):
        return Step(action, Rule("allow", Kind.READ))
    if action == "shell":
        command = str(args.get("command") or "")
        if not command.strip():
            raise ActionError("usage", "a command is required")
        cwd = expand(str(args.get("cwd") or home))
        if not cwd.is_dir():
            raise ActionError("not_found", f"{cwd} is not a folder")
        rule = on_computer(level, "command", str(cwd), command=command)
        if rule.decision == "deny" or closed.holds(cwd) or closed_in(command, cwd, closed):
            return Step(action, Rule("deny", rule.kind), cwd, command, "closed")
        if not boxed and rule.decision == "allow":
            # nothing holds the command to what is open here, so the person looks at it
            return Step(action, Rule("ask", rule.kind, rule.once), cwd, command, "unboxed")
        return Step(action, rule, cwd, command)
    if action == "open":
        url = str(args.get("url") or "").strip()
        if not url:
            raise ActionError("usage", "an address or a path is required")
        target = _address(url)
        if isinstance(target, str):
            web = urlsplit(target).scheme.lower() in ("http", "https", "mailto")
            rule = on_computer(level, "read" if web else "command", command="open")
            return Step(action, rule, None, target)
        if not target.exists():
            raise ActionError("not_found", f"{target} does not exist")
        doing = "read" if only_shown(target) else "command"
        rule = on_computer(level, doing, str(target), command="open")
        return _on_path(Step(action, rule, target, str(target)), closed)
    if action not in ("files", "file.get", "file.put"):
        raise ActionError("unknown_action", f"this computer does not do '{action}'")
    given = str(args.get("path") or home)
    path = expand(given)
    if action != "file.put":
        return _on_path(Step(action, on_computer(level, "read", str(path)), path), closed)
    rule = on_computer(level, "write", str(path), exists=path.exists())
    if rule.decision != "deny":
        spots = {path, _spelled(given, path)}
        why = (
            "startup"
            if any(starts_by_itself(p, home) for p in spots)
            else "covers"
            if any(in_the_way(p) for p in spots)
            else ""
        )
        if why:
            asked = Rule("ask", Kind.REPLACE, once=True, copy_first=rule.copy_first)
            return _on_path(Step(action, asked, path, why=why), closed)
    return _on_path(Step(action, rule, path), closed)


def _spelled(given: str, path: Path) -> Path:
    """The path as it was given, in its real folder: the last part may be a link that has a
    meaning of its own, such as a program that lies elsewhere."""
    said = Path(os.path.expandvars(os.path.expanduser(given)))
    if said.name in ("", ".."):
        return path
    return Path(os.path.realpath(said.parent)) / said.name


def _on_path(step: Step, closed: Closed) -> Step:
    if step.path is None:
        return step
    odd = os.name != "nt" and str(step.path).startswith(("/proc/", "/dev/", "/sys/"))
    if step.rule.decision == "deny" or odd or closed.holds(step.path):
        return Step(step.action, Rule("deny", step.rule.kind), step.path, step.text, "closed")
    return step


__all__ = [
    "ACTIONS",
    "SHOWN_WHOLE",
    "Closed",
    "Step",
    "closed_in",
    "judge",
    "only_shown",
    "starts_by_itself",
    "startup_places",
]
