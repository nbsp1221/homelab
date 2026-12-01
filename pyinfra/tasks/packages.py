from pyinfra import host
from pyinfra.api import deploy
from pyinfra.facts.deb import DebPackages
from pyinfra.operations import apt


@deploy("Configure baseline packages")
def install(*, refresh_index: bool = True) -> None:
    packages = host.data.get("baseline_packages", [])
    if not packages:
        return

    installed = host.get_fact(DebPackages)
    apt.packages(
        name="Install host baseline packages",
        packages=packages,
        update=refresh_index and not set(packages).issubset(installed),
        extra_install_args="--no-remove",
    )
