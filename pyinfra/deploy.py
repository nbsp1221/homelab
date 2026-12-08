from pyinfra import host

from tasks import docker, system, tailscale

system.install_baseline_packages()

if "cloud" in host.groups:
    system.configure_swap()
    docker.install()

if "oci" in host.groups:
    tailscale.install()
