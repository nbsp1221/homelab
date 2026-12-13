from shlex import join

from pyinfra import host
from pyinfra.api import deploy
from pyinfra.facts.deb import DebPackages
from pyinfra.facts.server import Command
from pyinfra.operations import apt, server

from tasks.swap import configure_swap as configure_swap


@deploy("Configure baseline packages")
def install_baseline_packages(*, refresh_index: bool = True) -> None:
    packages = host.data.get("baseline_packages", [])
    if not packages:
        return

    installed = host.get_fact(DebPackages)
    missing_packages = set(packages).difference(installed)
    apt.packages(
        name="Install host baseline packages",
        packages=packages,
        update=refresh_index and bool(missing_packages),
        extra_install_args="--no-remove",
    )

    # APT can otherwise autoremove an already-installed baseline dependency.
    automatic_packages = host.get_fact(Command, command="apt-mark showauto") or ""
    to_keep = sorted(set(packages).intersection(automatic_packages.splitlines()))
    if to_keep:
        server.shell(
            name="Keep baseline packages during autoremove",
            commands=join(["apt-mark", "manual", *to_keep]),
        )


@deploy("Upgrade system packages")
def upgrade_packages(*, refresh_index: bool = True) -> None:
    if refresh_index:
        apt.update(name="Refresh APT package metadata")

    apt.upgrade(name="Upgrade installed packages")


@deploy("Check whether a reboot is needed")
def report_reboot_requirement() -> None:
    server.shell(
        name="Report reboot requirement",
        commands=(
            "if test -e /var/run/reboot-required; then "
            "echo 'Reboot required: yes'; else echo 'Reboot required: no'; fi"
        ),
    )
