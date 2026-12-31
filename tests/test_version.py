"""One source for Puck's version and build (scripts/version.py)."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from nanomuse import __version__, release
from nanomuse.hub import actions
from nanomuse.server import update

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def version() -> ModuleType:
    spec = importlib.util.spec_from_file_location("puck_version", ROOT / "scripts" / "version.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def tree(version: ModuleType, tmp_path: Path) -> Path:
    """The files that carry a version, as they are here."""
    for name in [version.SOURCE, version.COPY, *version.rules(version.load())]:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    return tmp_path


def test_everything_here_agrees(version: ModuleType) -> None:
    assert version.sync(check=True) == []
    assert release.VERSION == __version__
    assert release.ID == version.package(version.load())


def test_the_next_build_reaches_every_file(version: ModuleType, tree: Path) -> None:
    old = version.load(tree)
    version.write(version.move(old), tree)
    new = version.load(tree)
    assert new["build"] == old["build"] + 1 and new["version"] == old["version"]
    assert set(new["builds"].values()) == {new["build"]}
    assert version.sync(tree, check=True) == []
    n = new["build"]
    project = (tree / "android/src/ios/Minis.xcodeproj/project.pbxproj").read_text("utf-8")
    assert f"CURRENT_PROJECT_VERSION = {n};" in project
    assert f"CURRENT_PROJECT_VERSION = {old['build']};" not in project
    gradle = (tree / "android/src/android/app/build.gradle.kts").read_text("utf-8")
    assert f"versionCode = {1000 + n}\n" in gradle
    compose = (tree / "server/docker-compose.yml").read_text("utf-8")
    assert f"image: puck-app:{new['version']}_{n}\n" in compose


def test_a_device_left_out_keeps_its_build(version: ModuleType) -> None:
    v = {"version": "1.1.0", "build": 18, "base": "nanoMuse 1.0.12"}
    v["builds"] = {"server": 18, "linux": 18, "ios": 18}
    new = version.move(v, only="server,ios")
    assert new["builds"] == {"server": 19, "linux": 18, "ios": 19}
    assert version.faults(new) == []
    assert version.move(v, at=21)["build"] == 21
    for wrong in ({"at": 18}, {"only": "windows"}, {"version": "1.0.12"}, {"version": "1.1.0"}):
        with pytest.raises(SystemExit):
            version.move(v, **wrong)


def test_a_merge_that_brings_other_numbers_is_noticed_and_undone(
    version: ModuleType, tree: Path
) -> None:
    init = tree / "nanomuse/__init__.py"
    init.write_text(init.read_text("utf-8").replace(__version__, "1.0.13"), encoding="utf-8")
    lock = tree / "web/package-lock.json"
    lock.write_text(lock.read_text("utf-8").replace(__version__, "1.0.13", 2), encoding="utf-8")
    assert version.sync(tree, check=True) == ["nanomuse/__init__.py", "web/package-lock.json"]
    version.sync(tree)
    assert f'__version__ = "{__version__}"' in init.read_text("utf-8")
    assert version.sync(tree, check=True) == []


def test_a_file_that_changed_its_shape_stops_before_anything_is_written(
    version: ModuleType, tree: Path
) -> None:
    (tree / "CITATION.cff").write_text("title: x\n", encoding="utf-8")
    before = (tree / "pyproject.toml").read_text("utf-8")
    (tree / version.SOURCE).write_text(json.dumps(version.move(version.load(tree))), "utf-8")
    with pytest.raises(SystemExit, match=r"CITATION\.cff"):
        version.sync(tree)
    assert (tree / "pyproject.toml").read_text("utf-8") == before


def test_the_version_is_newer_than_nanomuse_and_the_build_does_not_make_it_older() -> None:
    assert update.newer_than("v1.1.0", "1.0.12")
    assert not update.newer_than("1.1.0", "1.1.0+18") and not update.newer_than("1.1.0+18", "1.1.0")
    assert update.newer_than("1.1.1", "1.1.0+18")


def test_other_devices_learn_the_newest_builds() -> None:
    for operable in (True, False):
        said = actions.info(operable=operable)
        assert said["runtime"] == release.ID
        assert said["release"]["builds"] == release.BUILDS


@pytest.mark.skipif(sys.platform == "win32", reason="the script runs in bash")
def test_the_bump_script_passes_on_to_it() -> None:
    out = subprocess.run(
        ["bash", "scripts/release-bump.sh", "--check"], cwd=ROOT, capture_output=True, text=True
    )
    assert out.returncode == 0, out.stdout + out.stderr
    assert f"build {release.BUILD}" in out.stdout


def test_the_index_lists_the_releases_newest_first() -> None:
    spec = importlib.util.spec_from_file_location("index_json", ROOT / "release" / "index-json.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    said = [
        {"tag_name": "v1.1.0", "name": "Puck 1.1.0", "published_at": "2027-01-02T00:00:00Z"},
        {"tag_name": "v1.2.0", "name": "Puck 1.2.0", "draft": True},
        {
            "tag_name": "v1.1.1",
            "name": "Puck 1.1.1",
            "published_at": "2027-01-03T00:00:00Z",
            "assets": [{"name": "a.AppImage", "size": 5}, {"name": "index.json", "size": 1}],
        },
    ]
    index = module.index(said)
    assert [r["tag"] for r in index["releases"]] == ["v1.1.1", "v1.1.0"]
    assert index["releases"][0]["assets"] == [{"name": "a.AppImage", "size": 5}]
    assert update.latest_from_index(index) == "v1.1.1"
