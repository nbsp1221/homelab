import sys
from unittest.mock import Mock

import pytest

from tasks.egress_shaping import apply, deploy


@pytest.mark.parametrize(
    "pending,check,reload_unit,restart",
    [
        ("no", "0", False, False),
        ("yes", "0", True, False),
        ("no", "1", False, True),
        ("yes", "1", True, True),
    ],
)
def test_reconcile_unchanged_files(monkeypatch, pending, check, reload_unit, restart):
    def get_fact(fact, command):
        if "NeedDaemonReload" in command:
            return pending
        assert "--check" in command
        return check

    monkeypatch.setattr(deploy, "host", Mock(get_fact=get_fact))
    monkeypatch.setattr(deploy.apt, "packages", Mock())
    monkeypatch.setattr(deploy.files, "put", Mock(return_value=Mock(will_change=False)))
    monkeypatch.setattr(
        deploy.files, "template", Mock(return_value=Mock(will_change=False))
    )
    service = Mock()
    monkeypatch.setattr(deploy.systemd, "service", service)

    deploy.configure._inner(rate_mbit=20)

    assert service.call_args.kwargs["daemon_reload"] is reload_unit
    assert service.call_args.kwargs["restarted"] is restart


@pytest.fixture
def traffic_control(monkeypatch):
    tc = Mock()
    monkeypatch.setattr(apply, "default_uplink", lambda: "eth0")
    monkeypatch.setattr(apply, "json_output", tc.show)
    monkeypatch.setattr(apply.subprocess, "run", tc.run)
    return tc


@pytest.mark.parametrize(
    "root,expected",
    [
        ({}, 1),
        ({"kind": "tbf", "handle": "1a30:", "options": {"rate": 1_250_000}}, 1),
        ({"kind": "tbf", "handle": "1a30:", "options": {"rate": 2_500_000}}, 0),
    ],
)
def test_check_live_rate(monkeypatch, traffic_control, root, expected):
    monkeypatch.setattr(sys, "argv", ["shaper", "20", "--check"])
    traffic_control.show.return_value = [{"root": True, **root}]

    assert apply.main() == expected
    traffic_control.run.assert_not_called()


def test_preserve_unmanaged_root_qdisc(monkeypatch, traffic_control):
    monkeypatch.setattr(sys, "argv", ["shaper", "20"])
    traffic_control.show.return_value = [{"root": True, "kind": "tbf", "handle": "42:"}]

    with pytest.raises(SystemExit, match="not managed"):
        apply.main()
    traffic_control.run.assert_not_called()
