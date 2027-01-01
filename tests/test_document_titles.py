"""What a document calls itself (nanomuse/titles.py)."""

from __future__ import annotations

from pathlib import Path

import pytest

from nanomuse.titles import HEAD, LONGEST, document_title


def title(folder: Path, name: str, content: str | bytes) -> str:
    path = folder / name
    path.write_bytes(content.encode() if isinstance(content, str) else content)
    return document_title(folder, path)


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        ("<html><head><title>Rent &amp; power</title></head><body>", "Rent & power"),
        ("<TITLE lang='de'>\n  Zwei\n Zeilen </TITLE>", "Zwei Zeilen"),
        # markup in a title is text, to a browser as well
        ("<title><b>Hi</b><img src=x></title>", "<b>Hi</b><img src=x>"),
        ("<!-- <title>old</title> --><title>new</title>", "new"),
        ("<body><svg><title>A drawing</title></svg>", ""),
        ("<svg><title>A drawing</title></svg>", ""),
        ("<title>never closed", ""),
        ("<titles>no</titles>", ""),
        ("<!-- never closed <title>x</title>", ""),
        ("<h1>Only a heading</h1>", ""),
        ("", ""),
    ],
)
def test_a_page_is_named_by_its_title(tmp_path: Path, page: str, expected: str):
    assert title(tmp_path, "page.html", page) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("intro\n\n## The **plan** for [Kyoto](https://x.example) ##\n", "The plan for Kyoto"),
        ("---\ntitle: x\n# not this\n---\n# This", "This"),
        ("```sh\n# a comment\n```\n# After the code", "After the code"),
        ("    # code\n#hashtag\n", ""),
        ("Underlined\n====\n", "Underlined"),
        ("# snake_case and _stress_ and `code`", "snake_case and stress and code"),
        ("# <b>Bold</b> ![A cat](cat.png)", "Bold A cat"),
        ("just text", ""),
    ],
)
def test_a_markdown_text_is_named_by_its_first_heading(tmp_path: Path, text: str, expected: str):
    assert title(tmp_path, "note.md", text) == expected


def test_a_title_is_one_short_line_without_tricks(tmp_path: Path):
    assert title(tmp_path, "a.html", "<title>a\x00b\u202ecod.exe\u2066</title>") == "a bcod.exe"
    long = title(tmp_path, "b.md", "# " + "word " * 5000)
    assert len(long) <= LONGEST and long.endswith("…")
    assert title(tmp_path, "c.html", b"\xef\xbb\xbf<title>Gr\xfc\xdfe</title>") == "Gr\ufffd\ufffde"


def test_other_files_have_none_and_only_the_beginning_is_read(tmp_path: Path):
    assert title(tmp_path, "data.csv", "# no") == ""
    assert title(tmp_path, "late.md", "x\n" * HEAD + "# Late") == ""
    assert document_title(tmp_path, tmp_path / "gone.md") == ""
    (tmp_path / "folder.md").mkdir()
    assert document_title(tmp_path, tmp_path / "folder.md") == ""
