from pathlib import Path

from pyinfra import host
from pyinfra.api import deploy
from pyinfra.facts.server import Command
from pyinfra.operations import apt, files, systemd

ASSETS = Path(__file__).parent / "files"
HELPER = "/usr/local/sbin/homelab-egress-qos"
SERVICE = "homelab-egress-qos.service"


def _rate_is_applied(rate_mbit: int) -> bool:
    # An active oneshot service can outlive the kernel rule it installed.
    exit_code = host.get_fact(Command, command=f"{HELPER} {rate_mbit} --check; echo $?")
    return exit_code == "0"


@deploy("Limit uplink egress")
def limit_egress(rate_mbit: int) -> None:
    if type(rate_mbit) is not int or rate_mbit <= 0:
        raise ValueError("rate_mbit must be a positive integer")

    apt.packages(name="Install Linux traffic control", packages=["iproute2"])

    helper = files.put(
        name="Install the uplink shaper",
        src=str(ASSETS / "egress_qos.py"),
        dest=HELPER,
        user="root",
        group="root",
        mode="0755",
    )
    unit = files.template(
        name="Persist the egress limit at boot",
        src=str(ASSETS / f"{SERVICE}.j2"),
        dest=f"/etc/systemd/system/{SERVICE}",
        helper_path=HELPER,
        rate_mbit=rate_mbit,
        user="root",
        group="root",
        mode="0644",
    )

    # Also finish a pending reload if an earlier deploy stopped after writing the unit.
    pending_reload = host.get_fact(
        Command, command=f"systemctl show {SERVICE} -p NeedDaemonReload --value"
    )
    reload_unit = unit.will_change or pending_reload == "yes"
    # A pending daemon reload alone does not invalidate a live traffic limit.
    restart_shaper = (
        unit.will_change or helper.will_change or not _rate_is_applied(rate_mbit)
    )

    systemd.service(
        name="Enable and apply the uplink limit",
        service=SERVICE,
        enabled=True,
        running=True,
        daemon_reload=reload_unit,
        restarted=restart_shaper,
    )
