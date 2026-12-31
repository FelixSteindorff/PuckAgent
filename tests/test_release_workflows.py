"""What a release tag starts on GitHub: the workflow *release* and the tests, and nothing that came
from upstream."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def read(name: str) -> dict[Any, Any]:
    said = yaml.safe_load((WORKFLOWS / name).read_text("utf-8"))
    assert isinstance(said, dict)
    return said


def triggers(said: dict[Any, Any]) -> dict[str, Any]:
    # YAML 1.1 reads the key `on` as true
    on = said.get("on", said.get(True))
    if isinstance(on, str):
        return {on: None}
    return {name: None for name in on} if isinstance(on, list) else dict(on)


def runs_on_tags(said: dict[Any, Any]) -> bool:
    on = triggers(said)
    if "push" not in on:
        return False
    push = on["push"] or {}
    # without `branches` and `tags` a push means both
    return "tags" in push or not ({"branches", "branches-ignore"} & set(push))


def test_a_tag_starts_the_release_and_the_tests_and_nothing_else() -> None:
    # a merge of nanoMuse can bring the tags back into desktop-app.yml and harness.yml, and with
    # them installers Puck does not publish
    names = [p.name for p in WORKFLOWS.glob("*.y*ml")]
    assert sorted(n for n in names if runs_on_tags(read(n))) == ["ci.yml", "release.yml"]


def test_only_the_release_workflow_writes_to_a_release() -> None:
    for path in WORKFLOWS.glob("*.y*ml"):
        text = path.read_text("utf-8")
        writes = any(f"gh release {verb}" in text for verb in ("upload", "create", "edit"))
        assert writes == (path.name == "release.yml"), path.name
        if path.name != "release.yml":
            assert "release" not in triggers(read(path.name)), path.name


def test_the_release_stays_a_draft_and_the_index_waits_for_it() -> None:
    said = read("release.yml")
    draft = "\n".join(s.get("run", "") for s in said["jobs"]["draft"]["steps"])
    assert draft.count("gh release create") == 1 and "--draft" in draft
    assert "--draft=false" not in (WORKFLOWS / "release.yml").read_text("utf-8")
    assert "index.json" not in draft
    assert triggers(said)["release"] == {"types": ["published"]}
    assert "github.event_name == 'release'" in said["jobs"]["index"]["if"]
    assert "github.event_name != 'release'" in said["jobs"]["build"]["if"]
    assert said["permissions"] == {"contents": "read"}


def test_a_tag_needs_its_version_a_date_and_a_text(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("check_tag", ROOT / "release" / "check-tag.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / "nanomuse").mkdir()
    (tmp_path / "nanomuse" / "version.json").write_text(json.dumps({"version": "1.2.0"}), "utf-8")
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("## [1.2.0] - in progress\n", "utf-8")
    assert "1.2.0" in module.problems("v1.3.0", tmp_path)[0]
    assert len(module.problems("v1.2.0", tmp_path)) == 2
    changelog.write_text("## [1.2.0] - 2027-01-05\n", "utf-8")
    (tmp_path / "release" / "notes").mkdir(parents=True)
    (tmp_path / "release" / "notes" / "1.2.0.md").write_text("New.\n", "utf-8")
    assert module.problems("v1.2.0", tmp_path) == []


@pytest.mark.parametrize("name", ["desktop-app.yml", "harness.yml"])
def test_the_old_workflows_can_still_be_started_by_hand(name: str) -> None:
    assert "workflow_dispatch" in triggers(read(name))
