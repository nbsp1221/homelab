from pyinfra import host

from tasks import docker, egress_shaping, system, tailscale

system.install_baseline_packages()

if "cloud" in host.groups:
    system.configure_swap()

rate_mbit = host.data.get("egress_rate_mbit")
if rate_mbit is not None:
    egress_shaping.configure(rate_mbit=rate_mbit)

if "cloud" in host.groups:
    docker.install()

if "oci" in host.groups:
    tailscale.install()
