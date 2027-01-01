"""What was taken out stays out: a merge from upstream brings files and sentences
back without a conflict, and nobody would see it before a person does.

Android is not looked at for the words; it still carries some of this.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_SPEC = importlib.util.spec_from_file_location("gone", ROOT / "scripts" / "gone.py")
assert _SPEC and _SPEC.loader
gone = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(gone)

#: The apps' own words and code. The relay's page and console are held by their own tests.
TREES = (
    ("web/src", ("*.ts", "*.tsx")),
    ("android/src/ios/NanoMuse", ("*.swift",)),
    ("nanomuse", ("*.py",)),
)
WORDS = re.compile(
    r"(?-i:Star on GitHub)|already starred|StarNudge|StarWatch"
    r"|invite a friend|share your invite|pendingInvite"
    r"|free credit|starting allowance|free allowance is|the developer pays|paid by the developer"
    r"|Mainland China phone number or e-mail\"\)?, text:",
    re.IGNORECASE,
)


def test_the_files_do_not_come_back() -> None:
    # `python scripts/gone.py` names them, `--remove` takes them out again
    listed = gone.entries(gone.LIST.read_text("utf-8"))
    assert len(listed) > 100
    assert gone.back(listed, gone.git("ls-files")) == []


def test_the_list_is_read_as_it_is_written() -> None:
    there = ["a/b/new.py", "a/keep.py", "docs/README_fr.md", "x.py"]
    assert gone.back(["a/b/", "docs/README_*.md", "y.py"], there) == [there[0], there[2]]
    # a folder nothing is left of is one line, also for what upstream adds to it later
    assert gone.shortest(["a/b/c/1", "a/b/2", "a/3"], ["a/keep.py"]) == ["a/3", "a/b/"]


def test_the_words_do_not_come_back() -> None:
    found = []
    for tree, kinds in TREES:
        for kind in kinds:
            for path in (ROOT / tree).rglob(kind):
                if "static" in path.parts or ".test." in path.name:
                    continue
                for n, line in enumerate(path.read_text("utf-8").splitlines(), 1):
                    if not line.lstrip().startswith(("//", "#", "*")) and WORDS.search(line):
                        found.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()[:100]}")
    assert found == []


def test_the_iphone_has_no_words_left_for_them() -> None:
    text = (ROOT / "android/src/ios/Localizable.xcstrings").read_text("utf-8")
    assert not re.search(r"Help improve|Star on GitHub|Invite a friend|free allowance", text)
