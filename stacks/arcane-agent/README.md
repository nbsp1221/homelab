# Arcane Agent

Run this stack on a remote Docker host to connect it to [Arcane Manager](../arcane/README.md). The Agent uses the Docker socket and opens an outbound connection to the Manager. It publishes no ports. See the [official Agent setup](https://getarcane.app/docs/remote/agents).

## Install

The SSH login user needs Docker Compose and access to the Docker daemon. On Manager, open **Agents → Add Agent** and issue a single-use enrollment token. From the controller's `pyinfra/` directory, replace `mini-01` with the SSH alias and run:

```sh
uv run --locked pyinfra inventory.py tasks.arcane_agent.install --limit mini-01 --dry
uv run --locked pyinfra inventory.py tasks.arcane_agent.install --limit mini-01
```

The preview requires no credentials beyond SSH. On first apply, enter the reachable Manager HTTPS URL and paste the token at the hidden prompt. Each prompt only appears if its file is missing. For an unattended run, prepare the two files below on the target first. Never paste the token into a command line.

The task runs as the SSH login user. It creates `~/stacks/arcane-agent/` with mode `0700` and deploys:

| File | Mode | Purpose |
| --- | --- | --- |
| `compose.yaml` | `0600` | The Compose definition from this repository. |
| `.env` | `0600` | The Manager address, e.g. `ARCANE_MANAGER_API_URL=https://arcane.example.com`. |
| `enrollment-token.txt` | `0644` | The raw token on one line. The non-root Agent reads it through a mounted Compose secret. Keep the parent directory private. |

Keep both input files outside Git. Reapplying preserves their contents and runs Compose against the same project. Manager address changes or re-enrollment require an explicit edit on the target. For manual installation, prepare the same directory and files, copy the repository's `compose.yaml` there and run `docker compose up -d` in that directory.

## Move an existing installation

The task stops if the previous `~/compose/arcane-agent/` directory exists. For the previous repository layout, confirm that `~/stacks/arcane-agent/` is unused and that the running Compose project is named `arcane-agent`. As the owning user on the target, move its files:

```sh
mkdir -p ~/stacks
test ! -e ~/stacks/arcane-agent &&
  mv -T ~/compose/arcane-agent ~/stacks/arcane-agent &&
  mv ~/stacks/arcane-agent/.env.arcane-agent-token ~/stacks/arcane-agent/enrollment-token.txt
```

Run the install task from the controller. The updated Compose definition changes the secret source name, so Compose recreates the Agent with the new host file at the same container path. The tunnel briefly reconnects. Keep the project name and the existing `arcane-agent_arcane-data` volume. This move reuses the Agent identity without issuing another token.

## Verify and recover

Confirm **Online** in Manager and open the remote host's container list. Compose reports local container state; Manager reports whether the tunnel works. The Agent keeps its issued key in the named volume at `/app/data`. Retain the volume and the mounted token file when recreating the container. If the volume is lost, [re-enroll the existing Agent](https://getarcane.app/docs/remote/agents#re-enroll-an-agent) with a fresh token to retain its identity in Manager.
