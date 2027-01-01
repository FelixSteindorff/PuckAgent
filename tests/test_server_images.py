"""The ready server images: which source they stand for, when install.sh takes one, and that a draft
reaches nobody. Docker is a small script here; release/images-try.sh does it with the real one."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("bash"), reason="the server runs on Linux"
)
SERVICES = {"app": ".", "relay": "cloud", "voice": "voice"}
FILES = {
    "app": (
        "Dockerfile",
        ".dockerignore",
        "pyproject.toml",
        "README.md",
        "LICENSE",
        "nanomuse/version.json",
        "nanomuse/launch.py",
        "tresor/puck_proof/__init__.py",
        "config/config.example.toml",
    ),
    "relay": (
        "cloud/Dockerfile",
        "cloud/.dockerignore",
        "cloud/pyproject.toml",
        "cloud/README.md",
        "cloud/nanomuse_cloud/__init__.py",
    ),
    "voice": (
        "voice/Dockerfile",
        "voice/.dockerignore",
        "voice/requirements.txt",
        "voice/puck_voice/__init__.py",
    ),
}


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A checkout with a few files of each service."""
    root = tmp_path / "puck"
    for name in {n for names in FILES.values() for n in names} | {
        "server/docker-compose.yml",
        "server/image-source.sh",
        "server/install.sh",
    }:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, root / name)
    return root


def number(root: Path, service: str) -> str:
    script = root / "server" / "image-source.sh"
    said = subprocess.run(["bash", str(script), service], capture_output=True, text=True)
    assert re.fullmatch(r"[0-9a-f]{64}\n", said.stdout), said.stderr
    return said.stdout.strip()


def numbers(root: Path) -> dict[str, str]:
    return {service: number(root, service) for service in SERVICES}


@pytest.mark.parametrize("service", SERVICES)
def test_everything_the_image_copies_counts(service: str) -> None:
    folder = SERVICES[service]
    script = (ROOT / "server" / "image-source.sh").read_text("utf-8")
    line = re.search(rf"^  {service}\) parts=\((.*)\) ;;$", script, re.M)
    assert line
    parts = line[1].split()
    text = (ROOT / folder / "Dockerfile").read_text("utf-8")
    copied = [
        source
        for words in re.findall(r"^COPY (?!--from)(.+)$", text, re.M)
        for source in [w for w in words.split() if not w.startswith("--")][:-1]
    ]
    assert copied
    for source in copied:
        assert str(Path(folder, source)) in parts
    assert str(Path(folder, "Dockerfile")) in parts
    assert str(Path(folder, ".dockerignore")) in parts


def test_the_same_files_give_the_same_number(tree: Path, tmp_path: Path) -> None:
    before = numbers(tree)
    assert len(set(before.values())) == 3
    shutil.copytree(tree, tmp_path / "elsewhere")
    assert numbers(tmp_path / "elsewhere") == before
    # what Python and the tools leave behind is in no image; words elsewhere are not in it either
    (tree / "nanomuse" / "__pycache__").mkdir()
    (tree / "nanomuse" / "__pycache__" / "launch.cpython-312.pyc").write_bytes(b"x")
    (tree / "docs").mkdir()
    (tree / "docs" / "page.md").write_text("x", "utf-8")
    assert numbers(tree) == before


def test_a_change_counts_for_its_own_service(tree: Path) -> None:
    before = numbers(tree)
    (tree / "nanomuse" / "mine.py").write_text("x = 1\n", "utf-8")  # a file Git does not know
    after = numbers(tree)
    assert after["app"] != before["app"]
    assert (after["relay"], after["voice"]) == (before["relay"], before["voice"])
    (tree / "nanomuse" / "mine.py").unlink()
    assert numbers(tree) == before
    (tree / "nanomuse" / "launch.py").chmod(0o755)
    assert number(tree, "app") != before["app"]
    compose = tree / "server" / "docker-compose.yml"
    text = compose.read_text("utf-8")
    compose.write_text(text.replace("build: ../voice", "build: ../my-voice"), "utf-8")
    assert number(tree, "voice") != before["voice"]
    # the name of the image and how it is run are not the image
    compose.write_text(text.replace("pids_limit: 256", "pids_limit: 300"), "utf-8")
    assert number(tree, "relay") == before["relay"]


# What install.sh asks of docker, answered from two folders: here/ are the images of this machine,
# there/ the registry. A file is an image, its text the number of its source.
DOCKER = r"""#!/usr/bin/env bash
cd "$FAKE"; echo "$*" >> calls
file() { echo "$1" | tr '/:' '__'; }
case "$1 $2" in
  "compose "*) exit 0 ;;
  "buildx version") exit 0 ;;
  "buildx imagetools")
    [ ! -e away ] || { echo "dial tcp: no route to host" >&2; exit 1; }
    f="there/$(file "${@: -1}")"; [ -e "$f" ] || { echo "ERROR: denied" >&2; exit 1; }
    echo "{\"Labels\": {\"puck.source\": \"$(cat "$f")\"}}" ;;
  "pull -q")
    f="$(file "$3")"; [ ! -e broken ] || { echo "connection reset" >&2; exit 1; }
    cp "there/$f" "here/$f"; [ ! -e swapped ] || echo other > "here/$f" ;;
  "image inspect") cat "here/$(file "${@: -1}")" 2>/dev/null || exit 1 ;;
  "image rm") rm -f "here/$(file "$3")" ;;
  "tag "*) cp "here/$(file "$2")" "here/$(file "$3")" ;;
  "build -q")
    [ ! -e nobrowser ] || exit 1
    for a in "$@"; do case "$a" in READY=*) from="${a#READY=}" ;; esac; done
    while [ "$1" != -t ]; do shift; done; cp "here/$(file "$from")" "here/$(file "$2")" ;;
esac
"""
PLACE = "registry.example/puck"


class Machine:
    """install.sh from its choice of images on, without the rest of the installation."""

    def __init__(self, tree: Path, tmp: Path) -> None:
        self.tree, self.fake = tree, tmp / "fake"
        for name in ("bin", "here", "there"):
            (self.fake / name).mkdir(parents=True)
        docker = self.fake / "bin" / "docker"
        docker.write_text(DOCKER, "utf-8")
        docker.chmod(0o755)
        text = (tree / "server" / "install.sh").read_text("utf-8")
        tools = "\n".join(x for x in text.splitlines() if x.startswith(("say()", "die()")))
        start = text.index("# The ready images of a release carry")
        part = text[start : text.index("\nwait_for()")]
        (tree / "server" / "part.sh").write_text(f"set -euo pipefail\n{tools}\n{part}\n", "utf-8")
        found = re.search(r"puck-app:(\S+)", (tree / "server/docker-compose.yml").read_text())
        assert found
        self.tag = found[1]

    def publish(self, service: str, source: str | None = None, tag: str = "") -> None:
        name = f"{PLACE}/{service}:{tag or self.tag}".replace("/", "_").replace(":", "_")
        (self.fake / "there" / name).write_text(source or number(self.tree, service), "utf-8")

    def install(self, **env: str) -> tuple[str, str]:
        """What it said, and what it had docker do."""
        (self.fake / "calls").write_text("", "utf-8")
        said = subprocess.run(
            ["bash", "part.sh"],
            cwd=self.tree / "server",
            env={
                "PATH": f"{self.fake / 'bin'}:{os.environ['PATH']}",
                "FAKE": str(self.fake),
                "PUCK_IMAGES": PLACE,
                **{"WITH_BROWSER": "1", "VOICE": "yes", "TRESOR": "no", **env},
            },
            capture_output=True,
            text=True,
        )
        assert said.returncode == 0, said.stdout + said.stderr
        return said.stdout, (self.fake / "calls").read_text("utf-8")


@pytest.fixture
def machine(tree: Path, tmp_path: Path) -> Machine:
    return Machine(tree, tmp_path)


def built(calls: str) -> list[str]:
    said = re.search(r"^compose build (.*)$", calls, re.M)
    return said[1].split() if said else []


def test_a_release_is_downloaded_and_not_built(machine: Machine) -> None:
    for service in SERVICES:
        machine.publish(service)
    said, calls = machine.install()
    assert built(calls) == [] and "Building here" not in said
    assert "compose up -d --no-build --remove-orphans" in calls
    assert f"puck-app_{machine.tag}" in os.listdir(machine.fake / "here")
    # once more: nothing is downloaded again
    said, calls = machine.install()
    assert said.count("here already") == 3 and "pull" not in calls and built(calls) == []


def test_changed_files_are_built_and_nothing_is_downloaded_for_them(machine: Machine) -> None:
    for service in SERVICES:
        machine.publish(service)
    (machine.tree / "cloud/nanomuse_cloud/mine.py").write_text("x = 1\n", "utf-8")
    said, calls = machine.install()
    assert built(calls) == ["relay"]
    assert "relay: the files here are not those of the ready image" in said
    assert f"pull -q {PLACE}/relay" not in calls


def test_a_ready_image_from_before_a_change_is_not_kept(machine: Machine) -> None:
    for service in SERVICES:
        machine.publish(service)
    machine.install()
    (machine.tree / "nanomuse/mine.py").write_text("x = 1\n", "utf-8")
    assert built(machine.install()[1]) == ["app"]


def test_a_draft_is_not_found(machine: Machine) -> None:
    for service in SERVICES:
        machine.publish(service, tag=f"draft-{machine.tag}")
    said, calls = machine.install()
    assert built(calls) == ["app", "relay", "voice"]
    assert said.count("there is no ready image") == 3 and "draft" not in calls


@pytest.mark.parametrize(
    ("trouble", "words"),
    [
        ("away", "cannot be reached: dial tcp: no route to host"),
        ("broken", "the download failed: connection reset"),
        ("swapped", "the files here are not those of the ready image"),
    ],
)
def test_trouble_with_the_registry_means_building(
    machine: Machine, trouble: str, words: str
) -> None:
    for service in SERVICES:
        machine.publish(service)
    (machine.fake / trouble).touch()
    said, calls = machine.install()
    assert built(calls) == ["app", "relay", "voice"] and said.count(words) == 3
    assert not [n for n in os.listdir(machine.fake / "here") if n.startswith("puck-")]


def test_without_the_browser_on_it_the_app_is_built(machine: Machine) -> None:
    for service in SERVICES:
        machine.publish(service)
    (machine.fake / "nobrowser").touch()
    assert built(machine.install()[1]) == ["app"]


def test_what_has_no_ready_image_is_built(machine: Machine) -> None:
    for service in SERVICES:
        machine.publish(service)
    said, calls = machine.install(WITH_BROWSER="0", TRESOR="yes", VOICE="no")
    assert built(calls) == ["app", "tresor"]
    assert "voice" not in said


def test_building_when_asked_or_when_a_compose_file_of_ones_own_says_so(machine: Machine) -> None:
    for service in SERVICES:
        machine.publish(service)
    asked = machine.install(PUCK_BUILD="yes")
    own = machine.tree / "server" / "docker-compose.override.yml"
    own.write_text("services:\n  app:\n    build: {context: ../mine}\n", "utf-8")
    mine = machine.install()
    for _, calls in (asked, mine):
        assert "compose up -d --build --remove-orphans" in calls and "pull" not in calls
    assert "a Compose file of yours" in mine[0]
    # other settings in it do not touch the image
    own.write_text("services:\n  app:\n    environment: {A: b}  # build: no\n", "utf-8")
    assert "compose up -d --no-build" in machine.install()[1]


def test_what_may_not_be_passed_on_is_not_in_the_published_step() -> None:
    steps = re.split(r"(?m)^FROM ", (ROOT / "Dockerfile").read_text("utf-8"))
    published = next(s for s in steps if s.startswith("python:3.12-slim AS puck\n"))
    assert "playwright install-deps chromium" in published
    assert not re.search(r"playwright install (--with-deps )?chromium", published)
    assert "playwright install chromium" in steps[-1] and steps[-1].startswith("${READY}\n")
    script = (ROOT / "release" / "images.sh").read_text("utf-8")
    assert "--target puck " in script and re.search(r"^SERVICES=\(app relay voice\)$", script, re.M)


def test_the_workflow_writes_images_only_from_two_jobs_and_names_them_when_published() -> None:
    text = (ROOT / ".github" / "workflows" / "release.yml").read_text("utf-8")
    jobs = yaml.safe_load(text)["jobs"]
    writers = {n for n, j in jobs.items() if "packages" in (j.get("permissions") or {})}
    assert writers == {"upload-images", "publish-images"}
    runs = {n: "\n".join(s.get("run", "") for s in j["steps"]) for n, j in jobs.items()}
    assert {n for n, run in runs.items() if "docker login" in run} == writers
    assert [n for n, run in runs.items() if "images.sh publish" in run] == ["publish-images"]
    assert jobs["publish-images"]["if"] == "github.event_name == 'release'"
    upload = jobs["upload-images"]
    assert "refs/tags/v" in upload["if"] and "'push'" in upload["if"]
    assert set(upload["needs"]) == {"build", "images"}
    assert "upload-images" in jobs["draft"]["needs"]
    assert "images-try.sh" in runs["images"] and "images.sh check" in runs["images"]
