import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def arm_inventory(tmp_path):
    inventory = tmp_path / "inventory.py"
    data = {
        "fake_delay": 0,
        "fake_delay_jitter": 0,
        "fake_responses": {
            "ls -pdL *-release": [
                "/etc/os-release",
                "ID=ubuntu",
                "VERSION_ID=24.04",
                "VERSION_CODENAME=noble",
                "---",
            ],
            "dpkg --print-architecture": "arm64",
            "id -u && id -un": ["0", "root"],
        },
    }
    inventory.write_text(f'oci = [("@fake/arm", {data!r})]\ncloud = oci\n')
    return inventory


def run_fake(inventory, entry):
    return subprocess.run(
        [
            str(Path(sys.executable).with_name("pyinfra")),
            str(inventory),
            entry,
            "-vv",
            "-y",
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    "entry,initial", [("bootstrap.py", True), ("deploy.py", False)]
)
def test_oci_setup_on_simulated_arm_host(arm_inventory, entry, initial):
    result = run_fake(arm_inventory, entry)
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert ("cloud-init status --wait" in output) == initial
    assert "apt-get clean" not in output
    assert "autoremove --purge" not in output
    assert "docker-compose-plugin" in output
    assert "tailscale-archive-keyring.gpg" in output
    assert "systemctl enable tailscaled.service" in output
    assert "systemctl start tailscaled.service" in output
    assert "systemctl start docker.service" in output
    assert "homelab-egress-qos.service" not in output
    assert "tailscale up" not in output
    assert "/sbin/swapon /swapfile" in output
    assert any(line.endswith(" upgrade") for line in output.splitlines()) == initial


def test_baseline_selects_egress_limit_from_inventory(arm_inventory):
    with arm_inventory.open("a") as inventory:
        inventory.write('oci[0][1]["egress_rate_mbit"] = 17\n')

    result = run_fake(arm_inventory, "deploy.py")
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "systemctl enable homelab-egress-qos.service" in output


def test_bootstrap_wait_failure_stops_package_changes(arm_inventory):
    with arm_inventory.open("a") as f:
        f.write('oci[0][1]["fake_responses"]["cloud-init"] = {"success": False}\n')
    result = run_fake(arm_inventory, "bootstrap.py")
    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "cloud-init status --wait" in output
    assert not any(line.endswith(" upgrade") for line in output.splitlines())
    assert "systemctl start docker.service" not in output


def test_full_maintenance_on_simulated_host(arm_inventory):
    result = run_fake(arm_inventory, "tasks.maintenance.run")
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert any(line.endswith(" upgrade") for line in output.splitlines())
    assert "apt-get autoremove --purge -y" in output
    assert "apt-get clean" in output
    assert "/var/run/reboot-required" in output
