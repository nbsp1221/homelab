import json
from io import StringIO
from pathlib import Path

from pyinfra import host
from pyinfra.api import deploy
from pyinfra.facts.deb import DebPackages
from pyinfra.facts.server import Command
from pyinfra.operations import apt, files, server, systemd

from .apply import POLICY, validate_policy

ASSETS = Path(__file__).parent
# Reuse the installed unit and helper so upgrades replace the old fixed policy.
HELPER = "/usr/local/sbin/homelab-egress-qos"
SERVICE = "homelab-egress-qos.service"
TIMER = "homelab-egress-qos.timer"


def _configure_accounting():
    changed = False
    for key, value in {
        "UpdateInterval": 20,
        "SaveInterval": 1,
        "MonthRotate": 1,
        "UseUTC": 1,
        # Virtual NICs can exceed the default 1 Gbit/s fallback. Count every delta.
        "BandwidthDetection": 0,
        "MaxBandwidth": 0,
    }.items():
        # vnStat accepts mixed case and either whitespace or '=' after a key.
        pattern = "".join(f"[{c.lower()}{c.upper()}]" for c in key)
        setting = files.line(
            name=f"Configure vnStat {key}",
            path="/etc/vnstat.conf",
            line=rf"^[[:space:]]*{pattern}[[:space:]=].*$",
            replace=f"{key} {value}",
            extended_regex=True,
        )
        changed |= setting.will_change
    systemd.service(
        name="Record monthly traffic",
        service="vnstat",
        enabled=True,
        running=True,
        restarted=changed,
    )


@deploy("Shape uplink egress")
def configure() -> None:
    policy = host.data.get("egress_shaping")
    if policy is None:
        return
    validate_policy(policy)
    dynamic = len(policy) > 1
    packages = ["iproute2", "python3"]
    if dynamic:
        packages.append("vnstat")
    apt.packages(
        name="Install uplink tools",
        packages=packages,
        update=not set(packages).issubset(host.get_fact(DebPackages)),
        extra_install_args="--no-remove",
    )
    if dynamic:
        _configure_accounting()

    config = files.put(
        name="Set the egress tiers",
        src=StringIO(json.dumps(policy) + "\n"),
        dest=str(POLICY),
        user="root",
        group="root",
        mode="0644",
    )
    helper = files.put(
        name="Install the uplink shaper",
        src=str(ASSETS / "apply.py"),
        dest=HELPER,
        user="root",
        group="root",
        mode="0755",
    )
    register = dynamic and (
        helper.will_change
        or host.get_fact(Command, command=f"{HELPER} --register --check; echo $?")
        != "0"
    )
    if register:
        server.shell(
            name="Register the default uplink with vnStat",
            commands=f"{HELPER} --register",
            # Still start the fallback and timer when accounting is unavailable.
            _ignore_errors=True,
        )

    unit = files.template(
        name="Apply the egress policy at boot",
        src=str(ASSETS / "egress-shaping.service.j2"),
        dest=f"/etc/systemd/system/{SERVICE}",
        helper_path=HELPER,
        user="root",
        group="root",
        mode="0644",
    )
    timer = files.put(
        name="Install the egress timer",
        src=str(ASSETS / "egress-shaping.timer"),
        dest=f"/etc/systemd/system/{TIMER}",
        user="root",
        group="root",
        mode="0644",
    )

    pending = host.get_fact(
        Command, command=f"systemctl show {SERVICE} {TIMER} -p NeedDaemonReload --value"
    )
    reload_units = (
        unit.will_change or timer.will_change or "yes" in (pending or "").splitlines()
    )
    changed = unit.will_change or helper.will_change or config.will_change
    # A completed oneshot is normally inactive. Only start it when work is due.
    apply_now = (
        changed
        or register
        or host.get_fact(Command, command=f"{HELPER} --check; echo $?") != "0"
    )
    systemd.service(
        name="Reconcile the live uplink policy",
        service=SERVICE,
        enabled=bool(policy),
        running=True if apply_now else None,
        restarted=apply_now,
        daemon_reload=reload_units,
    )
    systemd.service(
        name="Schedule monthly usage checks",
        service=TIMER,
        enabled=dynamic,
        running=dynamic,
        restarted=dynamic and timer.will_change,
    )
