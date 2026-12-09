from pyinfra import host

from tasks import docker, qos, system, tailscale

rate_mbit = host.data.get("egress_rate_mbit")
if rate_mbit is not None:
    qos.limit_egress(rate_mbit=rate_mbit)

system.install_baseline_packages()

if "cloud" in host.groups:
    system.configure_swap()
    docker.install()

if "oci" in host.groups:
    tailscale.install()
