from pyinfra import host

from tasks import docker, packages, swap

packages.install()

if "cloud" in host.groups:
    swap.configure_swap()
    docker.install()
