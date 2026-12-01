# Beszel Agent

This Compose project runs an outbound-only agent that reports host and Docker metrics to a [Beszel Hub](../beszel-hub/README.md). For NVIDIA GPU metrics, see the [NVIDIA agent](../beszel-agent-nvidia/README.md).

The agent uses host networking for host interface metrics. `DISABLE_SSH=true` turns off its inbound SSH listener, and `BESZEL_HUB_URL` selects the Hub for its outbound WebSocket connection.

Container monitoring uses a direct Docker socket mount. The `:ro` mount protects the socket path from filesystem writes. Docker API access still carries the Docker daemon's privileges.

## Arcane Git Sync

Create a [Pull sync](https://getarcane.app/docs/docker/git-sync#create-a-git-synced-project) on the remote Agent that runs Beszel. Set the sync and Compose project name to `beszel-agent` and the Compose File Path to `stacks/beszel-agent/compose.yaml`. Supply `BESZEL_HUB_URL` and `BESZEL_AGENT_KEY` in the sync environment. The first pull runs when you save the sync. Turn off the previous controller's automatic deployment for this project before saving.

Before the first sync, create `BESZEL_AGENT_TOKEN` under **Projects → Variables** in Arcane. Use the existing system's token, or issue one with **Add System** in Beszel for a new host. Select only the target Agent, enable **Secret**, and leave **Inject into all containers** off. The Compose file passes this value to Beszel as `TOKEN`. Leave the token out of the sync's Environment Variables and project `.env`, which take precedence over the Agent-scoped variable.

When migrating, keep the existing system registration and data volume. After the updated Agent reports fresh metrics, you can remove its old token file. For manual Compose deployments, supply the token in the shell or a private project `.env`.

## Verify

Check that the Hub receives fresh host and Docker metrics. Keep the `beszel-agent-data` named volume and its associated system registration across deployments.

## Local validation

```bash
BESZEL_AGENT_KEY=placeholder BESZEL_AGENT_TOKEN=placeholder docker compose --env-file .env.example config --quiet
pnpm lint:compose
```
