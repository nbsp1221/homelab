import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from pyinfra.api.exceptions import DeployError

from tasks import dns


@pytest.mark.parametrize(
    "connection,expected",
    [
        ("35.235.240.0 1234 192.0.2.10 22", True),
        ("35.235.255.255 1234 192.0.2.10 22", True),
        ("35.235.239.255 1234 192.0.2.10 22", False),
        ("100.64.0.1 1234 192.0.2.10 22", False),
        ("2001:db8::1 1234 2001:db8::2 22", False),
        ("not-an-ip 1234 192.0.2.10 22", False),
        ("", False),
    ],
)
def test_migration_requires_the_independent_iap_connection(
    connection, expected
) -> None:
    assert dns.is_iap_connection(connection) is expected


@pytest.mark.parametrize("managed,configured", [(False, False), (True, True)])
def test_unmanaged_or_converged_hosts_have_no_operations(
    monkeypatch, managed, configured
) -> None:
    monkeypatch.setattr(
        dns,
        "host",
        SimpleNamespace(
            data=SimpleNamespace(manage_resolved_dns=managed),
            get_fact=lambda *a, **kw: "configured" if configured else "",
        ),
    )
    monkeypatch.setattr(
        dns.server, "shell", lambda **kw: pytest.fail("No migration should be planned")
    )
    dns.configure_dns._inner()


@pytest.mark.parametrize("ready,iap", [(False, True), (True, False), (True, True)])
def test_prerequisites_and_transport_are_checked_before_mutations(
    monkeypatch, ready, iap
) -> None:
    operations = []

    def fact(*args, **kwargs):
        command = kwargs["command"]
        if command == dns.DNS_STATE_COMMAND:
            return ""
        if command == dns.PREREQUISITES:
            return "ready" if ready else ""
        assert kwargs["_sudo"] is False
        return f"{'35.235.248.2' if iap else '100.64.0.1'} 1234 192.0.2.10 22"

    monkeypatch.setattr(
        dns,
        "host",
        SimpleNamespace(
            data=SimpleNamespace(manage_resolved_dns=True),
            get_fact=fact,
        ),
    )
    monkeypatch.setattr(dns.server, "shell", lambda **kw: operations.append(kw))
    if ready and iap:
        dns.configure_dns._inner()
        assert len(operations) == 1
    else:
        with pytest.raises(DeployError):
            dns.configure_dns._inner()
        assert not operations


@pytest.fixture
def dns_world(tmp_path):
    root = tmp_path / "root"
    for directory in [
        "etc",
        "run/systemd/resolve",
        "var/backups",
        "sys/class/net/tailscale0",
    ]:
        (root / directory).mkdir(parents=True, exist_ok=True)
    resolver = root / "etc/resolv.conf"
    resolver.write_text("# tailscale\nnameserver 100.100.100.100\n")
    stub = root / "run/systemd/resolve/stub-resolv.conf"
    stub.write_text("nameserver 127.0.0.53\n")
    upstream = root / "run/systemd/resolve/resolv.conf"
    upstream.write_text("nameserver 192.0.2.53\n")
    original_backup = root / "etc/resolv.pre-tailscale-backup.conf"
    original_backup.symlink_to(upstream)
    (root / "sys/class/net/tailscale0/ifindex").write_text("3\n")
    (root / "magic_dns_name").write_text("vm-1.tailnet.example.\n")
    tools = tmp_path / "bin"
    tools.mkdir()
    scripts = {
        "systemctl": """\
case "$1" in
  is-active|is-enabled) test ! -f "$ROOT/$1-$3" ;;
  stop) if test "$2" = tailscaled; then
    rm -f "$ROOT/configured"
    if test -L "$ROOT/etc/resolv.pre-tailscale-backup.conf"; then
      mv -f "$ROOT/etc/resolv.pre-tailscale-backup.conf" "$ROOT/etc/resolv.conf"
    fi
  fi ;;
  start) if test "$2" = tailscaled; then touch "$ROOT/configured"; fi ;;
  *) exit 99 ;;
esac
""",
        "busctl": """\
if test -f "$ROOT/configured"; then echo 'a(iay) 1 2 4 100 100 100 100';
else echo 'a(iay) 0'; fi
""",
        "tailscale": """\
case "$1" in
  wait) test -f "$ROOT/configured" ;;
  status)
    name=$(cat "$ROOT/magic_dns_name")
    printf '{"BackendState":"Running","CurrentTailnet":{"MagicDNSEnabled":true},'
    printf '"Self":{"DNSName":"%s","TailscaleIPs":["fd00::4","100.64.0.4"]}}\\n' "$name"
    ;;
  *) exit 99 ;;
esac
""",
        "docker": "exit 99\n",
        "getent": """\
for name; do :; done
case "$name" in
  deb.debian.org|metadata.google.internal) ;;
  "$(cat "$ROOT/magic_dns_name")") echo '100.64.0.4 STREAM' ;;
  *) exit 99 ;;
esac
""",
        "resolvectl": """\
for name; do :; done
case "$name" in
  deb.debian.org) ;;
  metadata.google.internal)
    address=169.254.169.254
    case " $* " in
      *" --synthesize=no "*)
        test ! -f "$ROOT/metadata_refused" || exit 1
        if test -f "$ROOT/metadata_wrong_ip"; then address=192.0.2.17; fi ;;
    esac
    echo "$name IN A $address" ;;
  "$(cat "$ROOT/magic_dns_name")")
    test ! -f "$ROOT/fail_dns" || exit 1
    address=100.64.0.4 link=tailscale0
    if test -f "$ROOT/wrong_address"; then address=100.64.0.5; fi
    if test -f "$ROOT/wrong_link"; then link=eth0; fi
    printf '%s IN A %s -- link: %s\\n' "$name" "$address" "$link"
    ;;
  *) exit 99 ;;
esac
""",
        "sleep": "exit 0\n",
        "ln": """\
if test -f "$ROOT/fail_link"; then exit 1; fi
exec /usr/bin/ln "$@"
""",
    }
    for name, body in scripts.items():
        f = tools / name
        f.write_text('#!/bin/sh\necho "' + name + ' $*" >> "$ROOT/log"\n' + body)
        f.chmod(0o700)

    def run(command, *, isolated_path=False):
        for path in [
            "/etc/resolv.pre-tailscale-backup.conf",
            "/etc/resolv.conf",
            "/run/systemd/resolve/stub-resolv.conf",
            "/var/backups/homelab-dns.",
            "/sys/class/net/tailscale0/ifindex",
        ]:
            command = command.replace(path, str(root) + path)
        path = str(tools) if isolated_path else f"{tools}:{os.environ['PATH']}"
        env = {**os.environ, "PATH": path, "ROOT": str(root)}
        return subprocess.run(
            ["/bin/sh", "-ec", command], env=env, text=True, capture_output=True
        )

    return root, resolver, original_backup, run


def test_missing_python_stops_preflight(dns_world) -> None:
    root, _, _, run = dns_world
    tools = root.parent / "bin"
    for name in ("awk", "timeout"):
        (tools / name).symlink_to(f"/usr/bin/{name}")
    (root / "configured").touch()

    assert run(dns.PREREQUISITES, isolated_path=True).stdout == ""
    (tools / "python3").symlink_to(sys.executable)
    assert run(dns.PREREQUISITES, isolated_path=True).stdout == "ready"


def test_generated_migration_preserves_data_and_converges(dns_world) -> None:
    root, resolver, _, run = dns_world
    assert run(dns.DNS_STATE_COMMAND).stdout == ""
    result = run(dns.build_dns_migration())
    assert result.returncode == 0, result.stderr
    assert resolver.is_symlink()
    assert resolver.read_text() == "nameserver 127.0.0.53\n"
    assert run(dns.DNS_STATE_COMMAND).stdout == "configured"
    assert run(dns.build_dns_verification()).returncode == 0
    backups = list((root / "var/backups").glob("homelab-dns.*"))
    assert len(backups) == 1
    assert (backups[0] / "resolv.conf").read_text().startswith("# tailscale")
    commands = (root / "log").read_text()
    assert commands.index("systemctl stop tailscaled") < commands.index("ln -sfnT")
    assert commands.index("ln -sfnT") < commands.index("systemctl start tailscaled")
    assert "docker" not in commands


@pytest.mark.parametrize(
    "failure", ["fail_link", "fail_dns", "metadata_refused", "metadata_wrong_ip"]
)
def test_failed_promotion_or_dns_verification_restores_original_files(
    dns_world, failure
) -> None:
    root, resolver, original_backup, run = dns_world
    original = resolver.read_bytes()
    link_target = os.readlink(original_backup)
    (root / failure).touch()
    result = run(dns.build_dns_migration())
    assert result.returncode != 0
    assert "restoration attempted" in result.stderr
    assert not resolver.is_symlink()
    assert resolver.read_bytes() == original
    assert os.readlink(original_backup) == link_target
    assert (root / "configured").exists()


def test_verification_discovers_the_current_magic_dns_name(dns_world) -> None:
    root, _, _, run = dns_world
    assert run(dns.build_dns_migration()).returncode == 0
    (root / "magic_dns_name").write_text("replacement.other-tailnet.example.\n")

    result = run(dns.build_dns_verification())

    assert result.returncode == 0, result.stderr
    assert "dns_ok=MagicDNS" in result.stdout
    assert "replacement.other-tailnet.example." not in result.stdout


@pytest.mark.parametrize("failure", ["wrong_address", "wrong_link"])
def test_verification_requires_the_expected_magic_dns_address_and_link(
    dns_world, failure
) -> None:
    root, _, _, run = dns_world
    assert run(dns.build_dns_migration()).returncode == 0
    (root / failure).touch()

    result = run(dns.build_dns_verification())

    assert result.returncode != 0
    assert "resolved did not return the node's IPv4 via tailscale0" in result.stderr


def test_verification_rejects_wrong_stub_even_when_queries_would_pass(
    dns_world,
) -> None:
    root, _, _, run = dns_world
    (root / "configured").touch()
    result = run(dns.build_dns_verification())
    assert result.returncode != 0
    if (root / "log").exists():
        assert "getent" not in (root / "log").read_text()


@pytest.mark.parametrize("service", ["systemd-resolved", "tailscaled"])
@pytest.mark.parametrize("check", ["is-active", "is-enabled"])
def test_each_required_service_must_be_active_and_enabled(
    dns_world, service, check
) -> None:
    root, _, _, run = dns_world
    assert run(dns.build_dns_migration()).returncode == 0
    (root / f"{check}-{service}").touch()
    assert run(dns.DNS_STATE_COMMAND).stdout == ""
    assert run(dns.build_dns_verification()).returncode != 0


def test_partial_stub_migration_still_requires_tailscale_registration(
    dns_world,
) -> None:
    _, resolver, _, run = dns_world
    resolver.unlink()
    resolver.symlink_to(resolver.parents[1] / "run/systemd/resolve/stub-resolv.conf")
    assert run(dns.DNS_STATE_COMMAND).stdout == ""
