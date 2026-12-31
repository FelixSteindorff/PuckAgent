"""Writes the iPhone's copy of what Puck's questions say, in every language the web app has.

    python scripts/reasons_json.py          # write
    python scripts/reasons_json.py --check  # exit 1 when the copy is stale (CI)

The server gives its reasons in English. The web app holds the translations: the shapes in
``web/src/i18n/reasons.json`` and the words in the dictionaries beside it. The iPhone reads the
same ones, made here into ``reasons.json`` in its bundle. What the server can say is collected
from the code itself, so a new reason without its translations fails here and in the tests.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nanomuse import permissions  # noqa: E402
from nanomuse.sentinel import gate, policy  # noqa: E402
from nanomuse.tools import computer, shell  # noqa: E402

I18N = ROOT / "web/src/i18n"
TARGET = ROOT / "android/src/ios/NanoMuse/Resources/reasons.json"
#: the web app's dictionary and the iPhone's name for the language
LANGUAGES = {"de": "de", "ja": "ja", "zh-CN": "zh-Hans"}
#: stands for what a sentence is filled with
GAP = "§"


def _text(node: ast.expr) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else GAP for v in node.values)
    if isinstance(node, ast.BinOp):
        return (_text(node.left) or GAP) + (_text(node.right) or GAP)
    return ""


def _sentences(node: ast.expr) -> Iterator[str]:
    if isinstance(node, ast.IfExp):
        yield from _sentences(node.body)
        yield from _sentences(node.orelse)
    elif isinstance(node, ast.List):
        for item in node.elts:
            yield from _sentences(item)
    elif isinstance(node, ast.ListComp):
        yield from _sentences(node.elt)
    elif isinstance(node, ast.BinOp) and isinstance(node.left, ast.List):
        yield from _sentences(node.left)
    elif text := _text(node):
        yield text


def warnings() -> set[str]:
    """What the tools put on a card, as the code writes it, with ``§`` for what is filled in."""
    out: set[str] = set()
    for path in (ROOT / "nanomuse").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            called = ast.unparse(node.func)
            if called.endswith("warnings.append"):
                out |= set(_sentences(node.args[0]))
            for word in node.keywords:
                if word.arg == "warnings" or (
                    word.arg == "reasons" and called.endswith("ApprovalRequest")
                ):
                    out |= set(_sentences(word.value))
    return out


def reasons() -> list[str]:
    """Everything a card can say that is the same each time."""
    said = [words for _, words in permissions.DANGEROUS_COMMANDS]
    source = (ROOT / "nanomuse/permissions.py").read_text("utf-8")
    said += re.findall(r'(?:return|append\() ?"((?:deletes|runs) [^"]+)"', source)
    said += [policy.STANDING, *policy.WHY.values(), "an unknown destination"]
    said += [gate.MADE_ADDRESS, gate.ANOTHER_ADDRESS, gate.ACTING_ADDRESS, gate.STAYS_HERE]
    said += [*shell._REACH_LABELS.values(), *computer._HEAVY_COMBOS.values()]
    said += sorted(w for w in warnings() if GAP not in w)
    return list(dict.fromkeys(said))


def shapes() -> dict[str, list[dict[str, Any]]]:
    found: dict[str, Any] = json.loads((I18N / "reasons.json").read_text("utf-8"))
    return {"shapes": found["shapes"], "labels": found["labels"]}


def dictionary(name: str) -> dict[str, str]:
    """The entries of one of the web app's dictionaries."""
    string = r'"(?:[^"\\]|\\.)*"'
    entry = rf"^  ({string}|\w+):\s*({string}),?\s*$"
    return {
        json.loads(k) if k.startswith('"') else k: json.loads(v)
        for k, v in re.findall(entry, (I18N / f"{name}.ts").read_text("utf-8"), re.MULTILINE)
    }


def build() -> str:
    known = shapes()
    keys = [s["say"] for group in known.values() for s in group] + ["Tidied memory", *reasons()]
    words: dict[str, dict[str, str]] = {key: {} for key in keys}
    missing = []
    for name, language in LANGUAGES.items():
        entries = dictionary(name)
        for key in words:
            if key in entries:
                words[key][language] = entries[key]
            else:
                missing.append(f"web/src/i18n/{name}.ts: {key}")
    if missing:
        raise SystemExit("no translation for\n  " + "\n  ".join(missing))
    return json.dumps({**known, "words": words}, ensure_ascii=False, indent=1) + "\n"


def main() -> None:
    made = build()
    if "--check" in sys.argv[1:]:
        if not TARGET.exists() or TARGET.read_text("utf-8") != made:
            raise SystemExit(f"{TARGET.relative_to(ROOT)} is stale: run scripts/reasons_json.py")
        return
    TARGET.write_text(made, "utf-8")


if __name__ == "__main__":
    main()
