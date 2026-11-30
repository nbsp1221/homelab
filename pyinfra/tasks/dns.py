import shlex
from ipaddress import ip_address, ip_network
from textwrap import dedent

from pyinfra import host
from pyinfra.api import deploy
from pyinfra.api.exceptions import DeployError
from pyinfra.facts.server import Command
from pyinfra.operations import server

IAP_RANGE = ip_network("35.235.240.0/20")
STUB_PATH = "/run/systemd/resolve/stub-resolv.conf"
RESOLV_PATH = "/etc/resolv.conf"
TAILSCALE_BACKUP = "/etc/resolv.pre-tailscale-backup.conf"
DNS_READY = dedent(
    f"""\
    test "$(readlink -f {RESOLV_PATH})" = {STUB_PATH} &&
    systemctl is-active --quiet systemd-resolved &&
    systemctl is-active --quiet tailscaled &&
    systemctl is-enabled --quiet systemd-resolved &&
    systemctl is-enabled --quiet tailscaled &&
    index=$(cat /sys/class/net/tailscale0/ifindex) &&
    busctl --system --auto-start=no get-property org.freedesktop.resolve1 \
      "/org/freedesktop/resolve1/link/$index" org.freedesktop.resolve1.Link DNS \
      | grep -Eq '(^| )2 4 100 100 100 100( |$)'
    """
).strip()
DNS_STATE_COMMAND = f"if {DNS_READY}; then printf configured; fi"
PREREQUISITES = dedent(
    f"""\
    for tool in busctl getent python3 resolvectl timeout awk; do
      command -v "$tool" >/dev/null || exit 0
    done
    if test -r {STUB_PATH} && test -r {RESOLV_PATH} &&
      ! test -d {RESOLV_PATH} &&
      systemctl is-enabled --quiet systemd-resolved &&
      systemctl is-enabled --quiet tailscaled &&
      tailscale wait --help >/dev/null 2>&1; then printf ready; fi
    """
)


# Runs on the target after Tailscale is ready, using the current device identity.
CHECK_MAGIC_DNS = dedent(
    """\
    import json
    import subprocess
    import sys
    from ipaddress import IPv4Address, ip_address

    def run_dns_command(*command):
        try:
            return subprocess.check_output(
                command, stderr=subprocess.DEVNULL, text=True, timeout=10
            )
        except (OSError, subprocess.SubprocessError):
            sys.exit(f"MagicDNS verification: {command[0]} failed")

    status_json = run_dns_command("tailscale", "status", "--json", "--peers=false")
    try:
        status = json.loads(status_json)
        if (
            status["BackendState"] != "Running"
            or not status["CurrentTailnet"]["MagicDNSEnabled"]
        ):
            sys.exit("Connect the node to a tailnet with MagicDNS enabled")
        node = status["Self"]
        name = node["DNSName"]
        if not isinstance(name, str) or not name.endswith("."):
            raise ValueError
        address = next(
            str(ip) for ip in map(ip_address, node["TailscaleIPs"])
            if isinstance(ip, IPv4Address)
        )
    except (KeyError, TypeError, ValueError, StopIteration):
        sys.exit("Could not read the node's MagicDNS name and IPv4 address")

    hosts = run_dns_command("getent", "ahostsv4", "--", name)
    if not any(line.split()[:1] == [address] for line in hosts.splitlines()):
        sys.exit("getent did not return the node's Tailscale IPv4")

    answer = run_dns_command(
        "resolvectl", "query", "--cache=no", "--synthesize=no",
        "--protocol=dns", "--type=A", "--", name,
    )
    expected_record = ["IN", "A", address, "--", "link:", "tailscale0"]
    if not any(line.split()[1:] == expected_record for line in answer.splitlines()):
        sys.exit("resolved did not return the node's IPv4 via tailscale0")
    print("dns_ok=MagicDNS")
    """
)


def is_iap_connection(connection: str) -> bool:
    fields = connection.split()
    if len(fields) != 4:
        return False
    try:
        return ip_address(fields[0]) in IAP_RANGE
    except ValueError:
        return False


def build_dns_verification() -> str:
    magic_dns_check = shlex.quote(CHECK_MAGIC_DNS)
    return dedent(
        f"""\
        set -eu
        if ! {{ {DNS_READY}; }}; then
          echo 'DNS must use the resolved stub and Tailscale link DNS' >&2
          exit 1
        fi
        timeout 10 getent ahostsv4 deb.debian.org >/dev/null
        timeout 10 resolvectl query --cache=no --type=A deb.debian.org >/dev/null
        echo dns_ok=deb.debian.org

        timeout 10 getent ahostsv4 metadata.google.internal >/dev/null
        metadata=$(LC_ALL=C timeout 10 resolvectl query --cache=no --synthesize=no \\
          --protocol=dns --type=A metadata.google.internal)
        if ! printf '%s\\n' "$metadata" | awk '
          $2 == "IN" && $3 == "A" && $4 == "169.254.169.254" {{ found=1 }}
          END {{ exit !found }}
        '; then
          echo 'GCP metadata DNS did not return the metadata IPv4 address' >&2
          exit 1
        fi
        echo dns_ok=metadata.google.internal

        LC_ALL=C python3 -c {magic_dns_check}
        """
    )


def build_dns_migration() -> str:
    verification = shlex.quote(build_dns_verification())
    # Keep stop/link/start in one remote command so a failed promotion can restore
    # both DNS files before pyinfra aborts. This must run over the independent IAP path.
    return dedent(
        f"""\
        set -eu
        umask 077
        backup=$(mktemp -d /var/backups/homelab-dns.XXXXXX)
        cp -a -- {RESOLV_PATH} "$backup/resolv.conf"
        if test -e {TAILSCALE_BACKUP} || test -L {TAILSCALE_BACKUP}; then
          cp -a -- {TAILSCALE_BACKUP} "$backup/tailscale-backup"
        fi
        rollback() {{
          status=$?
          trap - EXIT HUP INT TERM
          set +e
          systemctl stop tailscaled
          rm -f -- {RESOLV_PATH}
          cp -a -- "$backup/resolv.conf" {RESOLV_PATH}
          rm -f -- {TAILSCALE_BACKUP}
          if test -e "$backup/tailscale-backup" ||
            test -L "$backup/tailscale-backup"; then
            cp -a -- "$backup/tailscale-backup" {TAILSCALE_BACKUP}
          fi
          systemctl start tailscaled
          printf 'DNS migration failed; restoration attempted from %s\\n' "$backup" >&2
          exit "$status"
        }}
        trap rollback EXIT
        trap 'exit 129' HUP
        trap 'exit 130' INT
        trap 'exit 143' TERM
        systemctl stop tailscaled
        systemctl start systemd-resolved
        ln -sfnT -- {STUB_PATH} {RESOLV_PATH}
        systemctl start tailscaled
        tailscale wait --timeout=60s
        verified=false
        for attempt in 1 2 3 4 5; do
          if /bin/sh -ec {verification}; then verified=true; break; fi
          sleep 2
        done
        test "$verified" = true
        trap - EXIT HUP INT TERM
        printf 'DNS configured; rollback files retained in %s\\n' "$backup"
        """
    )


@deploy("Configure systemd-resolved DNS integration")
def configure_dns() -> None:
    if not host.data.manage_resolved_dns:
        return
    if host.get_fact(Command, command=DNS_STATE_COMMAND) == "configured":
        return
    if host.get_fact(Command, command=PREREQUISITES) != "ready":
        raise DeployError(
            "DNS migration requires existing enabled systemd-resolved/Tailscale, "
            "the resolver files and DNS verification tools; install/enroll separately"
        )
    connection = host.get_fact(
        Command, command='printf "%s" "$SSH_CONNECTION"', _sudo=False
    )
    if not is_iap_connection(connection):
        raise DeployError(
            "DNS migration stops Tailscale: use the independent GCP IAP SSH alias "
            "with --data ssh_hostname=<iap-alias>"
        )
    server.shell(
        name="Migrate DNS over IAP with local rollback and native DNS checks",
        commands=build_dns_migration(),
    )


@deploy("Verify managed DNS")
def verify_dns() -> None:
    if host.data.manage_resolved_dns:
        server.shell(
            name="Verify resolver integration and public, cloud and Tailscale DNS",
            commands=build_dns_verification(),
        )
