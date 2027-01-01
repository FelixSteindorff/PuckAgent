"""``scripts/puck_brand.py`` renames the agent and leaves Meta's product its name."""

import importlib.util
import sys
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parent.parent / "scripts" / "puck_brand.py"
_SPEC = importlib.util.spec_from_file_location("puck_brand", _PATH)
assert _SPEC and _SPEC.loader
puck_brand = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(puck_brand)


@pytest.mark.parametrize(
    "text",
    [
        "unrelated to Meta and its Muse product; Meta and Muse are trademarks",
        "Meta's Muse",
        "Meta’s Muse",
        "ohne Verbindung zu Meta und dessen Produkt Muse; Meta und Muse sind Marken",
    ],
)
def test_metas_product_keeps_its_name(text: str) -> None:
    assert puck_brand.rebrand(text, ".md") == text


def test_the_agent_is_renamed() -> None:
    text = "your Muse, the Mac's Muse, the phone and its Muse"
    assert puck_brand.rebrand(text, ".md") == "your Puck, the Mac's Puck, the phone and its Puck"


@pytest.mark.parametrize(
    ("kind", "text", "want"),
    [
        (".yml", "prefix: You are nanoMuse, an agent", "prefix: You are Puck, an agent"),
        (".yml", "id: nanomuse  # nanoMuse's preset", "id: nanomuse  # nanoMuse's preset"),
        (
            ".yml",
            "baseURL: !!js process.env.NANOMUSE_CLOUD_URL || 'https://cloud.nanomuse.cn'",
            "baseURL: !!js process.env.NANOMUSE_CLOUD_URL || 'https://puck-server.invalid'",
        ),
        (
            "Dockerfile",
            'image.source="https://github.com/nano-muse/nanoMuse"',
            'image.source="https://github.com/FelixSteindorff/PuckAgent"',
        ),
        (
            ".toml",
            'Homepage = "https://nanomuse.cn"',
            'Homepage = "https://github.com/FelixSteindorff/PuckAgent"',
        ),
        (".example", "INVITE_URL=https://nanomuse.cn/web/?invite=", "INVITE_URL="),
        (".example", "# nanoMuse Cloud: copy to .env", "# Puck Server: copy to .env"),
        (".md", "cd nanoMuse && open nanoMuse.app", "cd PuckAgent && open Puck.app"),
    ],
)
def test_settings_and_guides_are_renamed(kind: str, text: str, want: str) -> None:
    assert puck_brand.rebrand(text, kind) == want
    assert puck_brand.rebrand(want, kind) == want


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        (".toml", 'authors = [{ name = "nanoMuse Contributors" }]'),
        (
            ".yml",
            "copyright: GPL-3.0-or-later · the nanoMuse community · built on DeepSeek Harness",
        ),
        (".json", '"description": "Puck Desktop, built on nanoMuse and DeepSeek Harness."'),
        (".md", "Puck is a separate project; nanoMuse stopped at 59."),
        (".md", "([#664](https://github.com/nano-muse/nanoMuse/issues/664))"),
        (".md", "`deploy/nanomuse-hk/cloud.nanomuse.cn.caddy`"),
        (".md", "<!-- puck-brand: off -->\nnanoMuse's test group\n<!-- puck-brand: on -->\n"),
        (".md", "*nanoMuse Computer Use* in `~/nanoMuse/Library`"),
    ],
)
def test_upstream_keeps_its_name(kind: str, text: str) -> None:
    assert puck_brand.rebrand(text, kind) == text


def test_one_line_can_keep_a_stored_name() -> None:
    text = 'let old = "nanoMuse Cloud" // puck-brand: keep\nlet new = "nanoMuse Cloud"\n'
    want = 'let old = "nanoMuse Cloud" // puck-brand: keep\nlet new = "Puck Server"\n'
    assert puck_brand.rebrand(text, ".swift") == want
    # by this name the app knows a sign-in it must not offer for deletion
    path = _PATH.parent.parent / "android/src/ios/NanoMuse/NanoMuseOldProviders.swift"
    assert 'formerLabel = "nanoMuse Cloud"' in puck_brand.rebrand(path.read_text("utf-8"), ".swift")


def test_the_brand_goes_on_after_a_passage_about_upstream() -> None:
    text = "<!-- puck-brand: off -->\nnanoMuse\n<!-- puck-brand: on -->\nnanoMuse\n"
    assert puck_brand.rebrand(text, ".md").endswith("on -->\nPuck\n")


def test_every_file_the_script_names_is_there() -> None:
    root = _PATH.parent.parent
    gone = [t for t in puck_brand.TREES if not t.startswith("docs/zh/") and not (root / t).exists()]
    assert gone == []


def test_what_puck_is_built_on_keeps_its_name_in_every_language() -> None:
    for lang in ("de", "ja", "zh-CN"):
        text = (_PATH.parent.parent / "web" / "src" / "i18n" / f"{lang}.ts").read_text("utf-8")
        line = next(x for x in text.splitlines() if "GPL-3.0 and built on nanoMuse" in x)
        assert puck_brand.rebrand(line, ".ts") == line


def test_the_files_without_a_usual_ending_are_covered() -> None:
    kinds = {puck_brand.kind_of(Path(name)) for name in puck_brand.TREES}
    assert {"Dockerfile", ".yml", ".toml", ".example", ".sh", ".md"} <= kinds
    assert kinds - {""} <= puck_brand.KINDS


@pytest.mark.parametrize("given", ["--help", "--chek", "--ch", "web"])
def test_a_wrong_word_changes_no_file(monkeypatch: pytest.MonkeyPatch, given: str) -> None:
    monkeypatch.setattr(sys, "argv", ["puck_brand.py", given])
    monkeypatch.setattr(puck_brand, "tracked", lambda *_: pytest.fail("it began"))
    with pytest.raises(SystemExit) as end:
        puck_brand.main()
    assert end.value.code == (0 if given == "--help" else 2)
