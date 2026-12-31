"""What was taken out stays out: a merge from upstream brings files and sentences
back without a conflict, and nobody would see it before a person does.

Android and the older desktop app are not looked at; they still carry some of this.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FILES = (
    # the asks for a star
    "android/src/ios/NanoMuse/NanoMuseNudges.swift",
    "nanomuse/nudges.py",
    "web/src/components/StarNudge.tsx",
    "web/src/nudges.ts",
    # conversations kept to train models, and the operator's view of them
    "cloud/console/src/pages/Quality.tsx",
    "cloud/console/src/pages/SampleCard.tsx",
    "cloud/console/src/pages/Turns.tsx",
    "cloud/nanomuse_cloud/turnview.py",
    # invitations
    "cloud/console/src/pages/Invites.tsx",
)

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
    assert [name for name in FILES if (ROOT / name).exists()] == []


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
