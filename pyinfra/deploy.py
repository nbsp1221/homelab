from pyinfra import host

from tasks import docker, packages, swap, tailscale

packages.install()

if "cloud" in host.groups:
    swap.configure_swap()
    docker.install()

if "oci" in host.groups:
    tailscale.install()
