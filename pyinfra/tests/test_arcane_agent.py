import os
import subprocess
import sys
from pathlib import Path

import pytest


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
