# pyinfra

This executor applies the selected configuration to managed Linux hosts. Run pyinfra from a controller with OpenSSH access to the targets. After enrollment, use the Tailscale route. Managed hosts do not run a pyinfra agent. The GCP DNS procedure uses the target's system Python 3 to read Tailscale status.

## Scope

- Audit existing Debian and Ubuntu hosts.
- Maintain disk-backed swap and optionally enable zswap.
- Install current Docker Engine and Docker Compose from Docker's official
  repository.
- Manage the GCP host's systemd-resolved/Tailscale DNS integration through a dedicated, IAP-guarded deployment with local rollback and DNS verification.
- Bootstrap Arcane Agent on an explicitly selected Docker host.
- Run Docker upgrades and operating-system maintenance on explicit request.

Provision cloud resources, enroll Tailscale, and manage firewalls and secrets through their respective tools.

## Controller setup

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) on the controller, then synchronize the locked Python 3.12 environment from the repository root:

```bash
cd pyinfra
uv sync --locked
```

uv selects Python from `.python-version`, creates `.venv`, and installs the
exact dependency graph recorded in `uv.lock`. The virtual environment is local
runtime state and must not be committed.

## Validation

Run commands from this directory:

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run python -m compileall -q bootstrap.py deploy.py inventory.py group_data tasks tests
uv run pyinfra inventory.py debug-inventory
```

## Task layout

Keep standalone tasks in a single module. When a task ships scripts or
unit files, put them beside its `deploy.py` in a package under `tasks/`.
Use `__init__.py` only to export the public deploy functions. Callers import
the task the same way in either case, for example `from tasks import docker`.

## Operation

The public inventory names each target and records its desired configuration.
Keep connection details in the controller's `~/.ssh/config`. Use a separate
key for each controller and target pair. Give different login accounts on
the same host distinct aliases. Replace `cloud-01` with the inventory alias.

```sshconfig
Host cloud-01
    HostName cloud-01
    User ubuntu
    IdentityFile ~/.ssh/keys/cloud-01.ed25519
    IdentitiesOnly yes
    ForwardAgent no
    StrictHostKeyChecking yes
```

For first boot, set `HostName` to the reachable bootstrap address. Verify
the host key fingerprint through an independent channel such as the cloud
console, then record the verified key in `~/.ssh/known_hosts` for that
address. Keep strict host-key checking enabled when switching routes.

Verify both clients and run a read-only audit. Use `-vvv` to see the report.

```bash
ssh cloud-01 hostname
uv run --locked pyinfra inventory.py fact server.Hostname --limit cloud-01
uv run --locked pyinfra inventory.py tasks.audit.run \
  --limit cloud-01 --serial --yes -vvv
```

Use `--limit cloud` to select the cloud hosts or a host alias to select just one. The baseline installs the packages selected by each host group. The `home` group installs `smartmontools` for disk diagnostics with `sudo smartctl --scan`. The `cloud` group configures swap and Docker. The `oci` group also installs jq, tmux and the Tailscale client and enables tailscaled.

```bash
uv run --locked pyinfra inventory.py deploy.py \
  --limit cloud-01 --dry --diff --serial
```

Apply the baseline.

```bash
uv run --locked pyinfra inventory.py deploy.py \
  --limit cloud-01 --serial --yes
```

### Run a single baseline task

Use the same inventory and select one host. Substitute the task name from the table
to preview just that part of the baseline. To apply the previewed task, replace
`--dry --diff` with `--yes`.

```bash
uv run --locked pyinfra inventory.py tasks.system.configure_swap --limit cloud-01 --dry --diff
```

| Task | What to verify on the selected host |
| --- | --- |
| `tasks.system.configure_swap` | `swapon --show` lists one disk swap with the expected size and a matching boot entry. For hosts using zswap, `cat /sys/module/zswap/parameters/enabled` reports `Y` after reboot. |
| `tasks.system.upgrade_packages` | APT refreshes its index and upgrades eligible installed packages. |
| `tasks.system.install_baseline_packages` | `apt-mark showmanual` includes the packages selected in the inventory. An empty selection skips this task. |
| `tasks.egress_shaping.configure` | Check the [monthly TX policy](#uplink-egress-limit), the live root qdisc and the timer. |
| `tasks.docker.install` | `docker info` and `docker compose version` work in a new login session. |
| `tasks.tailscale.install` | `systemctl is-active tailscaled` reports `active`. A fresh install still requires a separate login to join the tailnet. |

### Disk swap and zswap

Cloud hosts default to 2048 MiB. The OCI group selects 4096 MiB and enables
zswap. Set `swap_size_mb` in group or host data to select the size in MiB.
Set `zswap_enabled` to `True` or `False` to manage kernel compression;
omitting it leaves the host's compression policy alone.

On ext4 or XFS the task can create a swap file at `swap_path`. It activates
the file before recording it in fstab. A single active disk swap elsewhere
with the requested size and an automatic fstab entry is reused. A conflicting
layout stops the deploy and reports the devices for review. The task does
not resize or disable existing swap. zswap uses the kernel's compressor and
pool defaults. A systemd tmpfiles rule reapplies the setting at boot.

### Uplink egress limit

Set `egress_shaping` in group or host data. The OCI policy uses decimal
terabytes of outbound traffic on the single IPv4/IPv6 default uplink.

```python
egress_shaping = [
    {"after_tb": 0, "rate_mbit": None},
    {"after_tb": 3, "rate_mbit": 300},
    {"after_tb": 5, "rate_mbit": 100},
    {"after_tb": 8, "rate_mbit": 20},
    {"after_tb": 9, "rate_mbit": 2},
]
```

Start at zero and list thresholds in ascending order. The last threshold
reached selects the speed in Mbit/s. `None` releases the managed limit.
Host traffic, Docker forwarding and encrypted Tailscale traffic share it
when they leave through that uplink. Receive traffic is unaffected.

The service applies the policy at boot. For multiple tiers a systemd timer
checks the current UTC calendar month every minute. The task registers the
default uplink with vnStat if missing and configures vnStat globally to
sample every 20 seconds and save every minute. It disables
bandwidth estimation and the speed ceiling so a virtual NIC's reported
speed cannot silently exclude high-volume samples. Check any existing
interface-specific overrides before deployment.

**Accounting starts with the data available to vnStat.** A mid-month install
does not backfill earlier transfers. An empty monthly history with a fresh
zero TX total starts at the first tier immediately. Missing, invalid or stale
data (over three minutes) or a stopped daemon selects 2 Mbit/s until the
next healthy check. If uplink registration fails, deployment warns and
continues. Rerun the task to register a missing interface after recovery.
The timer can lag behind traffic or stop altogether.
Local TX includes internal traffic and excludes other hosts. Keep provider
billing alerts enabled.

To migrate a fixed `egress_rate_mbit` override, replace it with one tier,
for example `egress_shaping = [{"after_tb": 0, "rate_mbit": 20}]`.
The task reuses the installed service and helper. One tier needs no timer.
Set `egress_shaping = []` and deploy to disable the service and timer and
release the managed limit. This preserves vnStat history. Omitting the key
or setting the entire policy to `None` skips management.

On the managed host, replace `<uplink>` with the default route's device.

```bash
ip route show default
vnstat -i <uplink> --json m 1
systemctl list-timers homelab-egress-qos.timer
journalctl -u homelab-egress-qos.service -n 10
tc -s qdisc show dev <uplink>
```

A completed oneshot normally shows as inactive. A limited uplink has a
`tbf` root with handle `1a30:`. The helper preserves unrelated custom roots
and reports a conflict instead of replacing them.

### First boot

Start with a reachable SSH alias and verify the new VM's host key. From this
directory, preview the bootstrap for a single new host, then apply it:

```bash
uv run --locked pyinfra inventory.py bootstrap.py --limit cloud-01 --dry --diff
uv run --locked pyinfra inventory.py bootstrap.py --limit cloud-01 --serial --yes -vvv
```

Bootstrap waits for cloud-init when installed, refreshes APT and upgrades
installed packages. It then runs the same group-specific baseline as
`deploy.py` and reports whether a reboot is needed (visible with `-vvv`).
Use `deploy.py` for later configuration changes and `tasks.maintenance.run`
for full maintenance, including removal of unused packages and cleanup of
downloaded package archives.

On a new OCI Ubuntu host, run `sudo tailscale up` over the initial SSH
connection and open its login URL. Keep that session open. Set the alias's
`HostName` to the Tailscale name or address and verify the same host key
for that destination. Run `ssh -S none cloud-01 hostname` to test a fresh
connection over the tailnet. Only then remove the temporary SSH ingress
rule and repeat the test. Reapplying the baseline preserves enrollment.

OS maintenance refreshes the APT index, installs the selected baseline packages, upgrades installed packages, and removes unused packages. Run either a Docker upgrade or general maintenance explicitly:

```bash
uv run --locked pyinfra inventory.py tasks.docker.upgrade \
  --limit cloud-01 --serial --dry
uv run --locked pyinfra inventory.py tasks.maintenance.run \
  --limit cloud-01 --serial --yes -vvv
```

GCP DNS changes are a separate [IAP-guarded procedure](DNS.md).

### Preview Docker on the mini server

Load the client key in the controller's SSH agent or select it in the alias's SSH configuration. Replace `mini-01` with the host alias from `inventory.py`.

```bash
uv run --locked pyinfra inventory.py tasks.docker.install \
  --limit mini-01 --dry
```

Docker installation adds the non-root SSH login account to the `docker` group. Start a new SSH session to use that membership. Docker group membership grants root-level privileges.

On hosts with password-protected sudo, add `--data _sudo=false` to plan using unprivileged facts. Use this override only for a preview. The install task follows Docker's [Ubuntu](https://docs.docker.com/engine/install/ubuntu/#install-using-the-repository) and [Debian](https://docs.docker.com/engine/install/debian/#install-using-the-repository) APT repository procedure. It downloads the signing key if the key is missing, its owner is not root, or Docker packages are missing. It refreshes repository metadata and ensures the packages and service are present. Review and remove any packages reported as conflicts before running the installer again. Use `tasks.docker.upgrade` to upgrade installed, unheld Docker packages. Both Docker tasks make APT stop when a package removal would be required. General package maintenance can also upgrade Docker during an explicit OS upgrade.

### Bootstrap Arcane Agent

Run `uv run --locked pyinfra inventory.py tasks.arcane_agent.install --limit mini-01` to install the Agent as the SSH login user. Add `--dry` to preview. See [Agent setup](../stacks/arcane-agent/README.md#install) for first-run inputs and migration. This task is independent of the cloud baseline.

Deploy and recover [Caddy](../compose/caddy-gcp/README.md) and [Arcane Manager](../stacks/arcane/README.md) through their Docker Compose procedures. Use [Arcane Git Pull](../arcane/syncs/README.md) for routine application updates.

## Project layout

- `inventory.py` defines the hosts and groups. `home` groups the home servers, and `cloud` combines the GCP and OCI groups. Select an individual server by host alias.
- `group_data/` holds common policy defaults. The controller supplies SSH settings.
- `deploy.py` composes the baseline. Run a single task by its dotted name.
- `tasks/` holds the reusable Python implementation and its helpers.
- `tests/`: local tests for inventory, safety, and generated commands.

## Updating controller dependencies

Change version constraints in `pyproject.toml`, then deliberately refresh and
verify the lockfile:

```bash
uv lock --upgrade
uv sync --locked
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

Commit `pyproject.toml` and `uv.lock` together.
