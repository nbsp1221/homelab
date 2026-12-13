import json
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
            "findmnt -n -o FSTYPE": "ext4",
            "df -B1 --output=avail": str(16 * 1024**3),
            "cat /sys/module/zswap/parameters/enabled": "N",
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
    assert "systemctl start homelab-egress-qos.service" in output
    assert "systemctl start homelab-egress-qos.timer" in output
    assert "systemctl enable vnstat.service" in output
    assert "systemd-tmpfiles --create" in output
    assert "tailscale up" not in output
    assert "/sbin/swapon /swapfile" in output
    assert any(line.endswith(" upgrade") for line in output.splitlines()) == initial


def test_registration_failure_keeps_fallback_and_timer(arm_inventory):
    with arm_inventory.open("a") as inventory:
        inventory.write(
            'oci[0][1]["fake_responses"]["homelab-egress-qos --register"] = '
            '{"success": False, "stderr": "vnStat database locked"}\n'
        )

    result = run_fake(arm_inventory, "deploy.py")
    output = result.stdout + result.stderr
    assert "vnStat database locked" in output
    assert result.returncode == 0, output
    assert "systemctl start homelab-egress-qos.service" in output
    assert "systemctl start homelab-egress-qos.timer" in output
    assert "systemctl start docker.service" in output


def test_host_can_skip_egress_limit(arm_inventory):
    with arm_inventory.open("a") as inventory:
        inventory.write('oci[0][1]["egress_shaping"] = None\n')

    result = run_fake(arm_inventory, "deploy.py")
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "homelab-egress-qos.service" not in output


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


@pytest.mark.parametrize(
    "device,size,options,reuse",
    [
        ("/swap.img", 4096, "sw", True),
        ("/swap.img", 4096, None, True),
        (None, 4096, "sw", False),
        ("/swap.img", 2048, "sw", False),
        ("/swap.img", 4096, "noauto,sw", False),
        ("/dev/zram0", 4096, "sw", False),
    ],
)
def test_existing_swap_is_preserved(arm_inventory, device, size, options, reuse):
    responses = {
        "swapon --show=NAME,SIZE": f"{device} {size * 1024**2 - 65536}",
        "findmnt --fstab": json.dumps(
            {"filesystems": [{"source": device, "options": options}]}
        ),
        "getconf PAGESIZE": "65536",
    }
    with arm_inventory.open("a") as inventory:
        inventory.write(f'oci[0][1]["fake_responses"].update({responses!r})\n')
    result = run_fake(arm_inventory, "tasks.system.configure_swap")
    output = result.stdout + result.stderr
    assert (result.returncode == 0) == reuse, output
    assert "/sbin/swapon /swapfile" not in output
    if reuse:
        assert "systemd-tmpfiles --create" in output
    else:
        assert ("Existing swap differs" if device else "Cannot resolve") in output
