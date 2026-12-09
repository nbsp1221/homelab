from io import StringIO
from pathlib import Path

from pyinfra import host
from pyinfra.api import deploy
from pyinfra.facts.server import Command
from pyinfra.operations import apt, files, systemd

HELPER = "/usr/local/sbin/homelab-egress-qos"
SERVICE = "homelab-egress-qos.service"


@deploy("Limit uplink egress")
def limit_egress(rate_mbit: int) -> None:
    if type(rate_mbit) is not int or rate_mbit <= 0:
        raise ValueError("rate_mbit must be a positive integer")

    apt.packages(name="Install Linux traffic control", packages=["iproute2"])
    helper = files.put(
        name="Install the uplink shaper",
        src=str(Path(__file__).parent / "files" / "egress_qos.py"),
        dest=HELPER,
        user="root",
        group="root",
        mode="0755",
    )
    unit = files.put(
        name="Persist the egress limit at boot",
        src=StringIO(f"""\
[Unit]
Description=Limit total uplink egress
Wants=network-online.target
After=network-online.target
Before=docker.service tailscaled.service

[Service]
Type=oneshot
ExecStart={HELPER} {rate_mbit}
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
"""),
        dest=f"/etc/systemd/system/{SERVICE}",
        user="root",
        group="root",
        mode="0644",
    )
    # An active oneshot service alone cannot tell us whether the qdisc survived.
    live = host.get_fact(
        Command,
        command=(
            f"if test -x {HELPER} && {HELPER} {rate_mbit} --check; then echo ok; fi"
        ),
    )
    reload_needed = host.get_fact(
        Command, command=f"systemctl show {SERVICE} -p NeedDaemonReload --value"
    )
    systemd.service(
        name="Enable and apply the uplink limit",
        service=SERVICE,
        enabled=True,
        running=True,
        daemon_reload=unit.will_change or reload_needed == "yes",
        restarted=helper.will_change or unit.will_change or live != "ok",
    )
