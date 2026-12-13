from pyinfra import host

from tasks import docker, egress_shaping, system, tailscale

system.install_baseline_packages()

if "cloud" in host.groups:
    system.configure_swap()

egress_shaping.configure()

if "cloud" in host.groups:
    docker.install()

if "oci" in host.groups:
    tailscale.install()
