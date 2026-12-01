# Beszel Agent

This Compose project runs an outbound-only agent that reports host and Docker metrics to a [Beszel Hub](../beszel-hub/README.md). For NVIDIA GPU metrics, see the [NVIDIA agent](../beszel-agent-nvidia/README.md).

The agent uses host networking for host interface metrics. `DISABLE_SSH=true` turns off its inbound SSH listener, and `BESZEL_HUB_URL` selects the Hub for its outbound WebSocket connection.

Container monitoring uses a direct Docker socket mount. The `:ro` mount protects the socket path from filesystem writes. Docker API access still carries the Docker daemon's privileges.

## Arcane Git Sync

1. Under **Projects → Variables**, create `BESZEL_AGENT_TOKEN` with the existing system's token, or issue one with **Add System** in Beszel for a new host. Select only the target Agent, enable **Secret**, and leave **Inject into all containers** off. Keep this variable out of the sync environment and project `.env`, which override the Agent-scoped value.
2. Wait for the target Agent to report `synced` for variable delivery (`arcane-cli variables sync --status`). For an existing automatic Pull sync, do this before publishing the Compose change. Keep its current Hub registration and data volume.
3. For a new sync, select the target Agent and create a [Pull sync](https://getarcane.app/docs/docker/git-sync#create-a-git-synced-project). Use `beszel-agent` as the sync and project name and `stacks/beszel-agent/compose.yaml` as the Compose File Path. Set `BESZEL_HUB_URL` and `BESZEL_AGENT_KEY` in the sync environment. Saving starts the first pull. When adopting a project, turn off the previous controller's automatic deployment first.

Compose supplies the registration token to Beszel through `TOKEN_FILE`. The new secret path makes Compose recreate the Agent when migrating from the legacy host file. Remove that file only after fresh metrics reach the existing system in the Hub. For later token rotations, wait for the new value to sync and deploy the project with **Force recreate** so the container receives the updated secret.

## Manual deployment

Use Docker Compose v2.8.0 or newer. Set the token in the shell or a private project `.env`. Create a new file with `install -m 0600 .env.example .env`. If one already exists, run `chmod 600 .env` before editing it.

After changing the token, run `docker compose up -d --force-recreate --no-deps beszel-agent` to load the new value. Confirm fresh metrics in the Hub.

## Verify

Check that the Hub receives fresh host and Docker metrics. Keep the `beszel-agent-data` named volume and its associated system registration across deployments.

## Local validation

```bash
BESZEL_AGENT_KEY=placeholder BESZEL_AGENT_TOKEN=placeholder docker compose --env-file .env.example config --quiet
pnpm lint:compose
```
