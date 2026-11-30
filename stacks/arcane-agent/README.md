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

For the previous repository layout, check the source before moving any files or stopping a running Agent. Substitute its actual deployment directory if it differs from the example.

```sh
cd ~/compose/arcane-agent
find . -maxdepth 1 '(' -name compose.override.yaml -o -name compose.override.yml \
  -o -name docker-compose.override.yaml -o -name docker-compose.override.yml ')' -print
docker ps --all --filter label=com.docker.compose.project=arcane-agent --format '{{.Names}} {{.Status}} {{.Label "com.docker.compose.project.working_dir"}}'
```

If the first command lists an override, reconcile its settings and move the file outside the project first. The second command includes stopped containers. If it lists another container or another deployment directory, resolve project ownership before continuing.

Prepare the destination parent and verify that you can write to and enter it. Check the source inputs, unused destination and retained identity volume before stopping the tunnel. Run the remaining steps only if all checks succeed.

```sh
test -f .env && test -f .env.arcane-agent-token &&
  mkdir -p ~/stacks && test -w ~/stacks && test -x ~/stacks &&
  test ! -e ~/stacks/arcane-agent && test ! -L ~/stacks/arcane-agent &&
  docker volume inspect arcane-agent_arcane-data --format '{{.Name}}'
```

If the container list showed only the expected Agent in this source directory, remove that container with `docker compose rm --stop --force arcane-agent`. If the list was empty because you already ran `docker compose down` and the volume check succeeded, skip container removal.

Move the files, keeping the volume. The management tunnel will reconnect after bootstrap. For a symlinked source, move the actual directory and remove the obsolete link before running bootstrap.

```sh
mv -T "$(pwd -P)" ~/stacks/arcane-agent &&
  mv ~/stacks/arcane-agent/.env.arcane-agent-token ~/stacks/arcane-agent/enrollment-token.txt
```

Run the install task from the controller. Keeping the project name and existing `arcane-agent_arcane-data` volume preserves the Agent identity.

## Verify and recover

Confirm **Online** in Manager and open the remote host's container list. Compose reports local container state; Manager reports whether the tunnel works. The Agent keeps its issued key in the named volume at `/app/data`. Retain the volume and the mounted token file when recreating the container. If the volume is lost, [re-enroll the existing Agent](https://getarcane.app/docs/remote/agents#re-enroll-an-agent) with a fresh token to retain its identity in Manager.

When Manager issues a fresh token for an existing Agent, replace `enrollment-token.txt` on the target, keep the parent directory private, and ensure the file remains readable by the Agent (mode `0644`). Then run the following in the Agent project directory. Recreation remounts the replacement file and reads it at startup. Verify **Online** and the container list on the same Agent in Manager.

```sh
docker compose up -d --force-recreate arcane-agent
```
