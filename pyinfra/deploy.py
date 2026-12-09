from pyinfra import host

from tasks import docker, qos, system, tailscale

system.install_baseline_packages()

if "cloud" in host.groups:
    system.configure_swap()

rate_mbit = host.data.get("egress_rate_mbit")
if rate_mbit is not None:
    qos.limit_egress(rate_mbit=rate_mbit)

if "cloud" in host.groups:
    docker.install()

if "oci" in host.groups:
    tailscale.install()
