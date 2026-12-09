from pyinfra.api import deploy
from pyinfra.operations import apt, server

from tasks import system


@deploy("Maintain host packages")
def run() -> None:
    apt.update(name="Refresh APT package metadata")
    system.install_baseline_packages(refresh_index=False)
    system.upgrade_packages(refresh_index=False)

    server.shell(
        name="Remove unused packages",
        commands="DEBIAN_FRONTEND=noninteractive apt-get autoremove --purge -y",
    )
    server.shell(name="Clean the APT package cache", commands="apt-get clean")

    system.report_reboot_requirement()
