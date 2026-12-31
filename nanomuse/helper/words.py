"""What a question says, in the person's language. The app shows and reads out these sentences as
they are, and the phone's card carries the same ones, so both say the same thing."""

from __future__ import annotations

import re
import unicodedata

from nanomuse.helper.rules import Step
from nanomuse.permissions import Kind

LANGUAGES = ("en", "de", "zh")

_WORDS: dict[str, tuple[str, str, str]] = {
    "title": (
        "Allow Puck to do this on {name}?",
        "Darf Puck das auf {name} tun?",
        "允许 Puck 在 {name} 上这样做吗？",
    ),
    "shell": (
        "Run a command in the folder {path}:\n{text}",
        "Einen Befehl ausführen, im Ordner {path}:\n{text}",
        "在文件夹 {path} 中运行命令：\n{text}",
    ),
    "new": ("Create a file: {path}", "Eine Datei anlegen: {path}", "新建文件：{path}"),
    "replace": (
        "Replace a file: {path}\nA copy of the old one is kept first.",
        "Eine Datei ersetzen: {path}\nVorher wird eine Kopie der alten abgelegt.",
        "替换文件：{path}\n会先保留旧文件的副本。",
    ),
    "open": ("Open: {text}", "Öffnen: {text}", "打开：{text}"),
    "destroy": (
        "This can delete something for good or do damage.",
        "Das kann etwas endgültig löschen oder Schaden anrichten.",
        "这可能会永久删除内容或造成损坏。",
    ),
    "send": (
        "This can send or publish something.",
        "Das kann etwas verschicken oder veröffentlichen.",
        "这可能会发送或发布内容。",
    ),
    "startup": (
        "A file in this place runs by itself, for example at the next sign-in.",
        "Eine Datei an dieser Stelle läuft später von allein, zum Beispiel bei der nächsten"
        " Anmeldung.",
        "放在这里的文件以后会自行运行，例如在下次登录时。",
    ),
    "covers": (
        "It covers or replaces a program or a menu entry of the same name and is then started"
        " in its place.",
        "Sie verdeckt oder ersetzt ein Programm oder einen Menüeintrag mit demselben Namen und"
        " wird dann an dessen Stelle gestartet.",
        "它会遮盖或替换同名的程序或菜单项，之后启动的就是它。",
    ),
    "unboxed": (
        "On this computer a command cannot be kept away from passwords and keys, so Puck asks"
        " about commands at every level.",
        "Auf diesem Rechner lässt sich ein Befehl nicht von Passwörtern und Schlüsseln"
        " fernhalten. Deshalb fragt Puck hier auf jeder Stufe nach Befehlen.",
        "在这台电脑上无法把命令与密码和密钥隔开，因此无论哪个级别，运行命令前 Puck 都会询问。",
    ),
    "once": (
        "A yes counts for this one step.",
        "Ein Ja gilt nur für diesen einen Schritt.",
        "同意只对这一步有效。",
    ),
    "task": (
        "A yes counts for steps of this kind in the same task, for an hour at most.",
        "Ein Ja gilt für Schritte dieser Art in derselben Aufgabe, höchstens eine Stunde lang.",
        "同意对同一任务中的同类步骤有效，最长一小时。",
    ),
    "level_title": (
        "Let Puck ask less often on {name}?",
        "Soll Puck auf {name} seltener fragen?",
        "让 Puck 在 {name} 上少问一些吗？",
    ),
    "level": (
        "Your Puck server wants the level {wanted} here. Until now it is {level}.\n{means}",
        "Dein Puck-Server möchte hier die Stufe {wanted}. Bisher gilt {level}.\n{means}",
        "你的 Puck 服务器想在这里使用“{wanted}”级别，目前是“{level}”。\n{means}",
    ),
    "level_note": (
        "If you did not change this yourself, do not allow it.",
        "Wenn du das nicht selbst umgestellt hast, erlaube es nicht.",
        "如果不是你自己改的，请不要允许。",
    ),
    "balanced_means": (
        "Puck then creates files without asking. It still asks before it replaces files or runs"
        " commands.",
        "Puck legt dann Dateien an, ohne zu fragen. Vor dem Ersetzen von Dateien und vor Befehlen"
        " fragt es weiter.",
        "之后 Puck 新建文件时不再询问，但替换文件和运行命令前仍会询问。",
    ),
    "independent_means": (
        "Puck then also replaces files and runs commands without asking. It always asks before"
        " sending, buying, deleting for good and dangerous commands.",
        "Puck ersetzt dann auch Dateien und führt Befehle aus, ohne zu fragen. Vor dem Senden,"
        " Kaufen, endgültigen Löschen und vor gefährlichen Befehlen fragt es immer.",
        "之后 Puck 替换文件和运行命令时也不再询问。发送、购买、永久删除和危险命令始终会询问。",
    ),
    "cautious": ("Cautious", "Vorsichtig", "谨慎"),
    "balanced": ("Balanced", "Ausgewogen", "平衡"),
    "independent": ("Independent", "Selbstständig", "自主"),
}


def say(lang: str, key: str, **values: str) -> str:
    at = LANGUAGES.index(lang) if lang in LANGUAGES else 0
    # one pass: a brace in a command is text, not a gap to fill
    return re.sub(r"\{(\w+)\}", lambda m: values[m.group(1)], _WORDS[key][at])


_GAP = re.compile(r"[ \t\u00a0\u2000-\u200a\u3000]{12,}|\n(?:[ \t]*\n){3,}")


def seen(text: str) -> str:
    """The text with everything said that an eye or a screen reader would pass over: characters
    without a shape, those that turn the reading direction, and long gaps that push the rest out
    of the window."""
    shown = []
    for char in text.replace("\r\n", "\n"):
        hidden = unicodedata.category(char) in ("Cc", "Cf", "Co", "Cs", "Zl", "Zp")
        shown.append(f"[U+{ord(char):04X}]" if hidden and char not in "\n\t" else char)

    def gap(match: re.Match[str]) -> str:
        space = match.group(0)
        lines = space.count("\n")
        return f"\n[{lines - 1} x \u21b5]\n" if lines else f" [{len(space)} x \u2423] "

    return _GAP.sub(gap, "".join(shown))


def step(lang: str, name: str, doing: Step) -> dict[str, str]:
    """The parts of a question about a step: ``title``, ``text`` and ``note``."""
    key = doing.action
    if key == "file.put":
        key = "replace" if doing.rule.copy_first else "new"
    notes = []
    if doing.why in ("startup", "covers", "unboxed"):
        notes.append(say(lang, doing.why))
    if doing.rule.kind is Kind.DESTROY:
        notes.append(say(lang, "destroy"))
    if doing.rule.kind is Kind.SEND:
        notes.append(say(lang, "send"))
    return {
        "title": say(lang, "title", name=seen(name)),
        "text": say(lang, key, path=seen(str(doing.path or "")), text=seen(doing.text)),
        "note": " ".join(notes),
    }


def level(lang: str, name: str, now: str, wanted: str) -> dict[str, str]:
    return {
        "title": say(lang, "level_title", name=seen(name)),
        "text": say(
            lang,
            "level",
            wanted=say(lang, wanted),
            level=say(lang, now),
            means=say(lang, f"{wanted}_means"),
        ),
        "note": say(lang, "level_note"),
    }


__all__ = ["LANGUAGES", "level", "say", "seen", "step"]
