# Arcane Agent

Run this stack on a remote Docker host to connect it to [Arcane Manager](../arcane/README.md). The Agent uses the Docker socket and opens an outbound connection to the Manager. It publishes no ports. See the [official Agent setup](https://getarcane.app/docs/remote/agents).

## Install

The SSH login user needs Docker Compose and access to the Docker daemon. On Manager, open **Agents → Add Agent** and issue a single-use enrollment token. From the controller's `pyinfra/` directory, replace `mini-01` with the SSH alias and run:

```sh
uv run --locked pyinfra inventory.py tasks.arcane_agent.install --limit mini-01 --dry
uv run --locked pyinfra inventory.py tasks.arcane_agent.install --limit mini-01
```

The preview requires no credentials beyond SSH. On first apply, enter the reachable Manager URL and paste the token at the hidden prompt. Each prompt only appears if its file is missing. For an unattended run, prepare both input files on the target first and add `--yes` to the apply command to skip pyinfra’s confirmation. Use HTTPS for enrollment across untrusted networks. HTTP relies on the transport already being protected. Never paste the token into a command line.

The task runs as the SSH login user. It creates `~/stacks/arcane-agent/` with mode `0700` and deploys:

| File | Mode | Purpose |
| --- | --- | --- |
| `compose.yaml` | `0600` | The Compose definition from this repository. |
| `.env` | `0600` | The Manager address, e.g. `ARCANE_MANAGER_API_URL=https://arcane.example.com`. |
| `enrollment-token.txt` | `0644` | The raw token on one line. The non-root Agent reads it through a mounted Compose secret. Keep the parent directory private. |

Keep both input files outside Git. Reapplying preserves their contents and runs Compose against the same project. Edit the Manager address on the target when it changes. For token replacement, follow the re-enrollment procedure below. For manual installation, prepare the same directory and files, copy the repository's `compose.yaml` there and run `docker compose up -d` in that directory.

## Move an existing installation

The task stops before making changes if the previous deployment directory exists, if a container from the Agent Compose project belongs to a different directory, or if the destination contains a Compose override. Review any override settings before migration. The bootstrap applies the repository Compose definition.

For the previous repository layout, verify that the destination is unused and the project is named `arcane-agent`. From the original deployment directory, remove **only the Agent container**, leaving the data volume in place. The management tunnel is unavailable until the task starts the Agent again. Other workloads keep running.

```sh
cd ~/compose/arcane-agent
docker compose rm --stop --force arcane-agent
```

Move the project files and rename the token file. Adapt the source path if you originally chose a different directory. For a symlinked installation, move the actual files and remove the obsolete link.

```sh
mkdir -p ~/stacks
test ! -e ~/stacks/arcane-agent &&
  mv -T ~/compose/arcane-agent ~/stacks/arcane-agent &&
  mv ~/stacks/arcane-agent/.env.arcane-agent-token ~/stacks/arcane-agent/enrollment-token.txt
```

Run the install task from the controller. Keeping the project name and existing `arcane-agent_arcane-data` volume preserves the Agent identity.

## Verify and recover

Confirm **Online** in Manager and open the remote host's container list. Compose reports local container state; Manager reports whether the tunnel works. The Agent keeps its issued key in the named volume at `/app/data`. Retain the volume and the mounted token file when recreating the container. If the volume is lost, [re-enroll the existing Agent](https://getarcane.app/docs/remote/agents#re-enroll-an-agent) with a fresh token to retain its identity in Manager.

When Manager issues a fresh token for an existing Agent, replace `enrollment-token.txt` on the target, keep the parent directory private, and ensure the file remains readable by the Agent (mode `0644`). Then run the following in the Agent project directory. Recreation remounts the replacement file and reads it at startup. Verify **Online** and the container list on the same Agent in Manager.

```sh
docker compose up -d --force-recreate arcane-agent
```
