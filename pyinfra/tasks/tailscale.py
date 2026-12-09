from io import StringIO

from pyinfra import host
from pyinfra.api import deploy
from pyinfra.api.exceptions import DeployError
from pyinfra.facts.deb import DebPackages
from pyinfra.facts.server import LinuxDistribution
from pyinfra.operations import apt, files, systemd

REPOSITORY = "https://pkgs.tailscale.com/stable/ubuntu"
KEY_PATH = "/usr/share/keyrings/tailscale-archive-keyring.gpg"
KEY_SHA256 = "3e03dacf222698c60b8e2f990b809ca1b3e104de127767864284e6c228f1fb39"


@deploy("Install Tailscale")
def install() -> None:
    distro = host.get_fact(LinuxDistribution)
    release = distro["release_meta"].get("VERSION_CODENAME")
    if (distro["name"] or "").lower() != "ubuntu" or not release:
        raise DeployError("Tailscale setup requires Ubuntu with a release codename")

    installed = host.get_fact(DebPackages)
    prerequisites = ["ca-certificates", "curl"]
    apt.packages(
        name="Install Tailscale repository prerequisites",
        packages=prerequisites,
        update=not set(prerequisites).issubset(installed),
        extra_install_args="--no-remove",
    )

    signing_key = files.download(
        name="Install the Tailscale repository signing key",
        src=f"{REPOSITORY}/{release}.noarmor.gpg",
        dest=KEY_PATH,
        sha256sum=KEY_SHA256,
        user="root",
        group="root",
        mode="0644",
    )

    source = files.put(
        name="Configure the Tailscale stable repository",
        src=StringIO(
            f"# Tailscale packages for ubuntu {release}\n"
            f"deb [signed-by={KEY_PATH}] {REPOSITORY} {release} main\n"
        ),
        dest="/etc/apt/sources.list.d/tailscale.list",
        user="root",
        group="root",
        mode="0644",
    )

    repository_changed = signing_key.will_change or source.will_change
    apt.packages(
        name="Install the Tailscale client",
        packages=["tailscale"],
        update="tailscale" not in installed or repository_changed,
        extra_install_args="--no-remove",
    )

    systemd.service(
        name="Enable and start tailscaled",
        service="tailscaled",
        running=True,
        enabled=True,
    )
