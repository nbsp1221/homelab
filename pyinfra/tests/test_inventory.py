import json
import subprocess
import sys
from pathlib import Path


def test_inventory_resolves_group_defaults_and_host_overrides(
    tmp_path,
) -> None:
    controller = tmp_path / "controller"
    group_data = controller / "group_data"
    group_data.mkdir(parents=True)
    (group_data / "all.py").write_text("_sudo = True\n")
    (group_data / "cloud.py").write_text("swap_size_mb = 2048\n")
    inventory = tmp_path / "private.py"
    inventory.write_text('cloud = [("cloud.example", {"swap_size_mb": 4096})]\n')
    result = subprocess.run(
        [
            str(Path(sys.executable).with_name("pyinfra")),
            str(inventory),
            "debug-inventory",
        ],
        cwd=controller,
        capture_output=True,
        text=True,
        check=True,
    )
    output = result.stdout + result.stderr
    assert "[cloud.example]" in output
    host_data = json.JSONDecoder().raw_decode(output[output.index("{") :])[0]
    assert host_data["_sudo"] is True
    assert host_data["swap_size_mb"] == 4096


def test_home_baseline_installs_packages_without_cloud_operations(tmp_path):
    inventory = tmp_path / "inventory.py"
    inventory.write_text(
        'cloud = ["@fake/cloud"]\n'
        'home = [("@fake/main", {"fake_delay": 0, "fake_delay_jitter": 0}), '
        '("@fake/mini", {"fake_delay": 0, "fake_delay_jitter": 0})]\n'
    )
    result = subprocess.run(
        [
            str(Path(sys.executable).with_name("pyinfra")),
            str(inventory),
            "deploy.py",
            "--limit",
            "home",
            "--dry",
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=True,
    )
    output = result.stdout + result.stderr
    connected = {
        line.split()[0] for line in output.splitlines() if line.endswith("Connected")
    }
    assert connected == {"[@fake/main]", "[@fake/mini]"}
    assert "Detected changes" in output
    assert "Install host baseline packages" in output
    assert "Configure swap file" not in output
    assert "Configure Docker Engine" not in output
