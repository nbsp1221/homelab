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

## Operation

The public inventory names the targets and records their desired configuration. Configure each alias in the controller's `~/.ssh/config` and independently verify the corresponding host key in `known_hosts`. Example:

```sshconfig
Host gcp-01
    HostName cloud.example.net
    User operator
    IdentityFile ~/.ssh/example-operator
    StrictHostKeyChecking yes
```

An SSH agent can supply the identity instead of an identity file. Verify the alias with both `ssh` and pyinfra's read-only `server.Hostname` fact. The inventory enforces strict host-key checking.

Replace `gcp-01` in the examples with the inventory alias.

Audit without changing host configuration:

```bash
uv run pyinfra inventory.py tasks.audit.run \
  --limit gcp-01 --serial --yes
```

Use `--limit cloud` to select the cloud hosts or a host alias to select just one. The baseline installs the packages selected by each host group. The `home` group installs `smartmontools` for disk diagnostics with `sudo smartctl --scan`. The `cloud` group configures swap and Docker. The `oci` group also installs jq, tmux and the Tailscale client and enables tailscaled.

```bash
uv run pyinfra inventory.py deploy.py \
  --limit gcp-01 --dry --diff --serial
```

Apply the baseline.

```bash
uv run pyinfra inventory.py deploy.py \
  --limit gcp-01 --serial --yes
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

Set a positive integer `egress_rate_mbit` in group data or a host's inventory
entry, for example `("edge.example", {"egress_rate_mbit": 20})`. The baseline
passes that rate to `tasks.qos.limit_egress(rate_mbit=...)`. A host without
this setting skips the task.

The task expects one uplink for the IPv4/IPv6 default routes in the main
routing table. It installs a systemd service that applies a Linux token bucket
to that device at boot. Host traffic, forwarded Docker bridge traffic and
encrypted Tailscale traffic share the rate when they leave through that device.
Receive traffic is unaffected. Other interfaces or policy-routed uplinks need
separate consideration. Removing the inventory setting alone does not remove
a previously applied limit.

After deployment, check `systemctl status homelab-egress-qos.service` and
`tc -s qdisc show dev <uplink>` on the managed host. The root qdisc should
report `tbf` and the configured rate.

### First boot

Start with a reachable SSH alias and verify the new VM's host key. From this
directory, preview the bootstrap for a single new host, then apply it:

```bash
uv run --locked pyinfra inventory.py bootstrap.py --limit cloud-01 --dry --diff
uv run --locked pyinfra inventory.py bootstrap.py --limit cloud-01 --serial --yes -vvv
```

Replace `cloud-01` with the host alias in the inventory. Bootstrap waits for
cloud-init when installed, refreshes APT, upgrades installed packages,
runs the same group-specific baseline as `deploy.py`, then reports whether
a reboot is needed (visible with `-vvv`). Use `deploy.py` for later
configuration changes and `tasks.maintenance.run` for full maintenance,
including removal of unused packages and cleanup of downloaded package archives.

On a new OCI Ubuntu host, run `sudo tailscale up` over the initial SSH
connection and open its login URL. Verify SSH through the new tailnet address
before switching the controller alias. Reapplying the baseline keeps existing
enrollment and does not invoke the login flow.

OS maintenance refreshes the APT index, installs the selected baseline packages, upgrades installed packages, and removes unused packages. Run either a Docker upgrade or general maintenance explicitly:

```bash
uv run pyinfra inventory.py tasks.docker.upgrade \
  --limit gcp-01 --serial --dry
uv run pyinfra inventory.py tasks.maintenance.run \
  --limit gcp-01 --serial --yes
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
