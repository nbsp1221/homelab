from pyinfra import host, local
from pyinfra.facts.server import Command

from tasks import system

# Wait before gathering package and filesystem facts for the baseline.
host.get_fact(
    Command,
    command="if command -v cloud-init >/dev/null; then cloud-init status --wait; fi",
)

system.upgrade_packages()
system.report_reboot_requirement()

local.include("deploy.py")
