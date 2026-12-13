import json
import subprocess
import sys
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from tasks.egress_shaping import apply, deploy


@pytest.mark.parametrize(
    "pending,check,reload_units,restart",
    [
        ("no", "0", False, False),
        ("yes", "0", True, False),
        ("no", "1", False, True),
        ("no\n\nyes", "1", True, True),
    ],
)
def test_reconcile_unchanged_files(monkeypatch, pending, check, reload_units, restart):
    def get_fact(fact, command=""):
        if fact is deploy.DebPackages:
            return {"iproute2": []}
        if "NeedDaemonReload" in command:
            return pending
        assert "--check" in command
        return check

    data = {"egress_shaping": [{"after_tb": 0, "rate_mbit": 20}]}
    monkeypatch.setattr(deploy, "host", Mock(get_fact=get_fact, data=data))
    monkeypatch.setattr(deploy.apt, "packages", Mock())
    for method in ("put", "template"):
        monkeypatch.setattr(
            deploy.files, method, Mock(return_value=Mock(will_change=False))
        )
    service = Mock()
    monkeypatch.setattr(deploy.systemd, "service", service)

    deploy.configure._inner()

    assert "python3" in deploy.apt.packages.call_args.kwargs["packages"]
    assert deploy.apt.packages.call_args.kwargs["update"]
    unit = next(
        c.kwargs
        for c in service.call_args_list
        if c.kwargs["service"].endswith(".service")
    )
    assert unit["daemon_reload"] is reload_units
    assert unit["restarted"] is restart
    assert unit["running"] is (True if restart else None)


TB = 10**12
POLICY = [
    {"after_tb": 0, "rate_mbit": None},
    {"after_tb": 1, "rate_mbit": 40},
    {"after_tb": 2, "rate_mbit": 10},
]
NOW = datetime(2026, 1, 1, 0, 1, tzinfo=UTC)


@pytest.fixture
def uplink(monkeypatch, tmp_path):
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(POLICY))
    monkeypatch.setattr(apply, "POLICY", path)
    monkeypatch.setattr(
        apply, "datetime", Mock(wraps=datetime, now=Mock(return_value=NOW))
    )
    monkeypatch.setattr(sys, "argv", ["shaper"])
    month = {"date": {"year": 2026, "month": 1}, "tx": TB, "rx": 9 * TB}
    stats = {
        "name": "eth0",
        "updated": {"timestamp": NOW.timestamp()},
        "traffic": {"month": [month]},
    }
    state = {"root": {}, "month": month, "stats": stats, "commands": []}

    def output(command, *args):
        if command == "ip":
            return [{"dev": "eth0"}]
        if command == "env":
            assert args[:2] == ("TZ=UTC", "vnstat")
            return {"interfaces": [stats]}
        assert command == "tc"
        return [{"root": True, **state["root"]}]

    def run(command, **kwargs):
        if command[:2] == ["systemctl", "is-active"]:
            if state.get("stopped"):
                raise subprocess.CalledProcessError(3, command)
        else:
            state["commands"].append(command)

    monkeypatch.setattr(apply, "json_output", output)
    monkeypatch.setattr(apply.subprocess, "run", run)
    return state


@pytest.mark.parametrize(
    "tx,rate", [(0, None), (TB - 1, None), (TB, 40), (2 * TB - 1, 40), (2 * TB, 10)]
)
def test_only_monthly_tx_selects_the_tier(uplink, tx, rate):
    uplink["month"]["tx"] = tx
    assert apply.main() == 0
    if rate is None:
        assert not uplink["commands"]
    else:
        (command,) = uplink["commands"]
        assert command[:3] == ["tc", "qdisc", "replace"]
        assert f"{rate}mbit" in command


@pytest.mark.parametrize("actual,expected", [(None, 1), (20, 1), (40, 0)])
def test_read_only_check_and_repair(uplink, monkeypatch, actual, expected):
    if actual:
        uplink["root"] = {
            "kind": "tbf",
            "handle": "1a30:",
            "options": {"rate": actual * 125_000},
        }
    monkeypatch.setattr(sys, "argv", ["shaper", "--check"])
    assert apply.main() == expected
    assert not uplink["commands"]
    monkeypatch.setattr(sys, "argv", ["shaper"])
    assert apply.main() == 0
    assert len(uplink["commands"]) == expected


@pytest.mark.parametrize(
    "failure", ["stopped", "stale", "missing", "invalid", "old_month"]
)
def test_unusable_accounting_limits_egress(uplink, failure, capsys):
    if failure == "stopped":
        uplink["stopped"] = True
    elif failure == "stale":
        uplink["stats"]["updated"]["timestamp"] -= 300
    elif failure == "missing":
        uplink["stats"]["traffic"] = {"month": [], "total": {"tx": 1}}
    elif failure == "invalid":
        uplink["month"]["tx"] = -1
    else:
        uplink["month"]["date"] = {"year": 2025, "month": 12}
    assert apply.main() == 0
    assert "2mbit" in uplink["commands"][0]
    assert "fallback" in capsys.readouterr().err


def test_vnstat_29_uses_utc_date_and_time(uplink):
    uplink["stats"]["updated"] = {
        "date": {"year": 2026, "month": 1, "day": 1},
        "time": {"hour": 0, "minute": 0},
    }
    assert apply.main() == 0
    assert "40mbit" in uplink["commands"][0]


def test_register_only_missing_uplink(uplink, monkeypatch):
    tracked = Mock(return_value="eth01\nveth0\n")
    monkeypatch.setattr(apply.subprocess, "check_output", tracked)
    monkeypatch.setattr(sys, "argv", ["shaper", "--register", "--check"])
    assert apply.main() == 1
    assert not uplink["commands"]
    monkeypatch.setattr(sys, "argv", ["shaper", "--register"])
    assert apply.main() == 0
    tracked.return_value += "eth0\n"
    assert apply.main() == 0
    assert uplink["commands"] == [
        ["vnstat", "--add", "-i", "eth0"],
        ["systemctl", "reload-or-restart", "vnstat"],
    ]


def test_disabled_policy_leaves_foreign_root_alone(uplink):
    apply.POLICY.write_text("[]")
    uplink["root"] = {"kind": "fq_codel", "handle": "42:"}
    assert apply.main() == 0
    assert not uplink["commands"]


def test_fresh_counter_starts_unlimited(uplink):
    uplink["stats"]["traffic"] = {"month": [], "total": {"tx": 0}}
    assert apply.main() == 0
    assert not uplink["commands"]


def test_new_month_releases_only_managed_limit(uplink):
    uplink["root"] = {"kind": "tbf", "handle": "1a30:", "options": {"rate": 250_000}}
    uplink["month"]["tx"] = 0
    assert apply.main() == 0
    (command,) = uplink["commands"]
    assert command[:3] == ["tc", "qdisc", "del"]
    assert "1a30:" in command


@pytest.mark.parametrize("usage", [0, TB])
def test_preserve_unmanaged_root_qdisc(uplink, usage):
    uplink["root"] = {"kind": "tbf", "handle": "42:"}
    uplink["month"]["tx"] = usage
    with pytest.raises(SystemExit, match="not managed"):
        apply.main()
    assert not uplink["commands"]


@pytest.mark.parametrize(
    "policy", [POLICY[1:], POLICY + POLICY, [{"after_tb": 0, "rate_mbit": 0}]]
)
def test_reject_invalid_tiers_before_install(policy, monkeypatch):
    monkeypatch.setattr(deploy, "host", Mock(data={"egress_shaping": policy}))
    with pytest.raises(ValueError):
        deploy.configure._inner()
