import os
import subprocess
import sys
from pathlib import Path

import pytest
from pyinfra.api.exceptions import DeployError

from tasks.arcane_agent import manager_url


@pytest.fixture(autouse=True)
def docker_cli(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    executable = bindir / "docker"
    executable.write_text(
        '#!/bin/sh\n[ "$1" = ps ] || exit 2\nprintf "%s" "$TEST_PROJECT_DIRECTORY"\n'
    )
    executable.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    monkeypatch.setenv("TEST_PROJECT_DIRECTORY", "")


def run_install(home, *args):
    return subprocess.run(
        [
            str(Path(sys.executable).with_name("pyinfra")),
            "@local",
            "tasks.arcane_agent.install",
            *args,
        ],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "HOME": str(home)},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def test_first_install_preview_needs_no_input_and_writes_nothing(tmp_path):
    result = run_install(tmp_path, "--dry", "--diff")
    assert result.returncode == 0, result.stdout
    assert "Create enrollment-token.txt on first install" in result.stdout
    assert not (tmp_path / "stacks").exists()


def test_legacy_install_stops_before_creating_another_project(tmp_path):
    legacy = tmp_path / "compose/arcane-agent"
    legacy.mkdir(parents=True)
    result = run_install(tmp_path, "--yes")
    assert result.returncode != 0
    assert "Migrate the existing" in result.stdout
    assert not (tmp_path / "stacks").exists()


@pytest.mark.parametrize("missing", [".env", "enrollment-token.txt"])
def test_missing_input_in_unattended_apply_preserves_existing_input(tmp_path, missing):
    directory = tmp_path / "stacks/arcane-agent"
    directory.mkdir(parents=True, mode=0o700)
    existing = directory / ("enrollment-token.txt" if missing == ".env" else ".env")
    contents = "synthetic-private-input"
    existing.write_text(contents)
    result = run_install(tmp_path, "--yes", "--diff")
    assert result.returncode != 0
    assert "interactive terminal or pre-stage" in result.stdout
    assert contents not in result.stdout
    assert existing.read_text() == contents
    assert not (directory / missing).exists()


def test_foreign_project_stops_before_writing(tmp_path, monkeypatch):
    other = str(tmp_path / "custom-deployment")
    monkeypatch.setenv("TEST_PROJECT_DIRECTORY", other)
    result = run_install(tmp_path, "--yes")
    assert result.returncode != 0
    assert f"Compose project in {other}" in result.stdout
    assert not (tmp_path / "stacks").exists()


@pytest.mark.parametrize("use_alias", [False, True])
def test_missing_running_project_directory_stops_before_writing(
    tmp_path, monkeypatch, use_alias
):
    storage = tmp_path / "disk"
    storage.mkdir()
    stacks = tmp_path / "stacks"
    stacks.symlink_to(storage, target_is_directory=True)
    missing = (storage if use_alias else stacks) / "arcane-agent"
    monkeypatch.setenv("TEST_PROJECT_DIRECTORY", str(missing))
    result = run_install(tmp_path, "--yes")
    assert result.returncode != 0
    assert f"Compose project in {missing}" in result.stdout
    assert not missing.exists()


def test_project_reapply_accepts_an_alias_to_the_same_directory(tmp_path, monkeypatch):
    storage = tmp_path / "disk"
    project = storage / "arcane-agent"
    project.mkdir(parents=True)
    (tmp_path / "stacks").symlink_to(storage, target_is_directory=True)
    monkeypatch.setenv("TEST_PROJECT_DIRECTORY", str(project))
    result = run_install(tmp_path, "--dry")
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize(
    "filename", ["compose.override.yaml", "docker-compose.override.yml"]
)
def test_override_reported_before_changing_inputs(tmp_path, filename):
    directory = tmp_path / "stacks/arcane-agent"
    directory.mkdir(parents=True)
    override = directory / filename
    override.write_text("services: {}")
    result = run_install(tmp_path, "--yes")
    assert result.returncode != 0
    assert f"override before applying: {override}" in result.stdout
    assert not (directory / "compose.yaml").exists()


@pytest.mark.parametrize(
    "address",
    ["https://manager.test:3552x", "https://manager.test:65536", "https://[bad"],
)
def test_invalid_manager_address_is_rejected(address):
    with pytest.raises(DeployError):
        manager_url(address)


@pytest.mark.parametrize(
    "address", ["https://manager.test:3552", "http://manager.test"]
)
def test_valid_manager_address_is_preserved(address):
    assert manager_url(address) == address
