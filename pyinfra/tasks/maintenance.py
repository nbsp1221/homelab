from pyinfra.api import deploy
from pyinfra.operations import apt, server

from tasks import packages


@deploy("Update system packages")
def update_system(*, full_maintenance: bool = False) -> None:
    apt.update(name="Refresh APT package metadata", cache_time=0)
    if full_maintenance:
        packages.install(refresh_index=False)
    apt.upgrade(name="Upgrade installed packages", auto_remove=False)
    if full_maintenance:
        server.shell(
            name="Remove unused packages",
            commands="DEBIAN_FRONTEND=noninteractive apt-get autoremove --purge -y",
        )
    server.shell(name="Clean the APT package cache", commands="apt-get clean")
    server.shell(
        name="Report reboot requirement",
        commands=(
            "if test -e /var/run/reboot-required; then "
            "echo 'Reboot required: yes'; else echo 'Reboot required: no'; fi"
        ),
    )


@deploy("Maintain host packages")
def run() -> None:
    update_system(full_maintenance=True)
