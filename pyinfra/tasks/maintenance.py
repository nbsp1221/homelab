from pyinfra.api import deploy
from pyinfra.operations import apt, server

from tasks import packages


@deploy("Check whether a reboot is needed")
def report_reboot_requirement() -> None:
    server.shell(
        name="Report reboot requirement",
        commands=(
            "if test -e /var/run/reboot-required; then "
            "echo 'Reboot required: yes'; else echo 'Reboot required: no'; fi"
        ),
    )


@deploy("Maintain host packages")
def run() -> None:
    apt.update(name="Refresh APT package metadata")
    packages.install(refresh_index=False)
    packages.upgrade(refresh_index=False)
    server.shell(
        name="Remove unused packages",
        commands="DEBIAN_FRONTEND=noninteractive apt-get autoremove --purge -y",
    )
    server.shell(name="Clean the APT package cache", commands="apt-get clean")
    report_reboot_requirement()
