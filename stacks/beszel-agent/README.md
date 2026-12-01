# Beszel Agent

This Compose project runs an outbound-only agent that reports host and Docker metrics to a [Beszel Hub](../beszel-hub/README.md). [Host overrides](../../hosts/) add support for local storage devices and NVIDIA GPUs.

The agent uses host networking for host interface metrics. `DISABLE_SSH=true` turns off its inbound SSH listener, and `BESZEL_HUB_URL` selects the Hub for its outbound WebSocket connection.

The agent connects to a [Docker socket proxy](https://github.com/wollomatic/socket-proxy/tree/1.14.0) through a private Unix socket. Only the proxy mounts the host Docker socket. A named volume shares the filtered socket with the agent. The proxy allows the GET requests Beszel uses for Docker metrics, container logs and inspection, image metadata, and host information. It runs with all Linux capabilities dropped and publishes no port. The pinned proxy image provides amd64, arm64 and ARMv7 builds. ARMv6 hosts need a compatible proxy image.

On home servers the [pyinfra baseline](../../pyinfra/README.md#operation) installs `smartmontools` for host diagnostics. Run `sudo smartctl --scan` to identify devices for a host override. The container uses the `smartctl` bundled in its hardware-specific image and needs access to the selected devices.

## Arcane Git Sync

1. Under **Projects → Variables**, create `BESZEL_AGENT_TOKEN` with the existing system's token, or issue one with **Add System** in Beszel for a new host. Select only the target Agent, enable **Secret**, and leave **Inject into all containers** off. Keep this variable out of the sync environment and project `.env`, which override the Agent-scoped value.
2. Wait for the target Agent to report `synced` for variable delivery (`arcane-cli variables sync --status`). For an existing automatic Pull sync, do this before publishing the Compose change. Keep its current Hub registration and data volume.
3. For a new sync, select the target Agent and create a [Pull sync](https://getarcane.app/docs/docker/git-sync#create-a-git-synced-project). Use `beszel-agent` as the project name for a new standard agent and `stacks/beszel-agent/compose.yaml` as the Compose File Path. For an existing project or hardware override, follow [Hardware overrides](#hardware-overrides). Set `BESZEL_HUB_URL` and `BESZEL_AGENT_KEY` in the sync environment. Saving starts the first pull. If the new project is stopped after the pull, deploy it from its project page. When adopting a project, turn off the previous controller's automatic deployment first.

Compose supplies the registration token to Beszel through `TOKEN_FILE`. The new secret path makes Compose recreate the Agent when migrating from the legacy host file. Remove that file only after fresh metrics reach the existing system in the Hub. For later token rotations, wait for the new value to sync and deploy the project with **Force recreate** so the container receives the updated secret.

## Hardware overrides

Use the base file alone for cloud agents. For a new physical host, select **Create a new project** in the Pull sync editor. For an existing installation, edit its current Pull sync. Set **Compose File Path** to `stacks/beszel-agent/compose.yaml` and **Compose Override File** to `hosts/<hostname>/beszel-agent/compose.override.yaml`. Set the Hub URL and public key in the sync variables, with the token already synced to the target Agent. Leave **Sync Files** off. Saving a new sync pulls both files. After editing a paused sync, run **Sync from Git**. Deploy a stopped new project after checking the files. The NVMe configuration uses the Alpine agent with smartctl. The NVIDIA configuration reserves an NVIDIA GPU and retains the extra disk and systemd service filters. The extra filesystem mount measures disk usage; SMART reads drive health from the mapped devices.

When migrating from the former NVIDIA stack, pause Auto Sync before the branch containing the removal is merged. Keep the existing Arcane project and its name (`beszel-agent-nvidia` for that stack) so Compose reuses the named identity volume. After the merge, edit both paths in the same sync, keep the Hub URL, public key and Agent-scoped secret, and remove the former hardware variables from its sync environment. Run **Sync from Git**, confirm fresh metrics on the existing Hub system, and restore its sync schedule. Check GPU, SMART, filesystem and Docker charts for that host.

## Manual deployment

Use Docker Compose v2.8.0 or newer. Set the token in the shell or a private project `.env`. Create a new file with `install -m 0600 .env.example .env`. If one already exists, run `chmod 600 .env` before editing it.

For a host override, run Compose with both files on every command. The NVIDIA override also requires the NVIDIA Container Toolkit. Use the existing project name on migrations.

```bash
# From the repository root, with the Beszel variables exported in the shell
docker compose -f stacks/beszel-agent/compose.yaml \
  -f "hosts/$(hostname)/beszel-agent/compose.override.yaml" up -d
```

After changing the token, run `docker compose up -d --force-recreate beszel-agent` to load the new value. Include the same file options for a host override. Confirm fresh metrics in the Hub.

## Verify

Check that the Hub receives fresh host and Docker metrics. Keep the `beszel-agent-data` named volume and its associated system registration across deployments.

## Local validation

Run from the stack directory with your configured local `.env`.

```bash
docker compose config --quiet
pnpm lint:compose
```
