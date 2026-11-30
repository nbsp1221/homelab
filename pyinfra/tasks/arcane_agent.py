from getpass import getpass
from pathlib import Path
from shlex import quote
from sys import stdin
from urllib.parse import urlsplit

from pyinfra import host, state
from pyinfra.api import deploy
from pyinfra.api.exceptions import DeployError
from pyinfra.facts.files import Directory, File
from pyinfra.facts.server import Command, Home
from pyinfra.operations import docker, files, python

COMPOSE_FILE = Path(__file__).resolve().parents[2] / "stacks/arcane-agent/compose.yaml"


def manager_url(value: str) -> str:
    url = value.strip()
    try:
        parsed = urlsplit(url)
        port = parsed.port  # Access validates the syntax and TCP port range.
    except ValueError as exc:
        raise DeployError("Enter a valid Manager hostname and port") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or port == 0
        or not parsed.hostname
        or parsed.username is not None
        or parsed.query
        or parsed.fragment
        or any(c.isspace() or c in "'\\" for c in url)
    ):
        raise DeployError("Enter the HTTP(S) Manager URL without credentials")
    return url


def create_input(path: str, *, token: bool) -> None:
    if not stdin.isatty() or state.inventory.len_active_hosts() != 1:
        raise DeployError(
            "Select one Agent in an interactive terminal or pre-stage " + path
        )

    if token:
        value = getpass(f"{host.name} enrollment token: ").strip()
        if not value or any(c.isspace() for c in value):
            raise DeployError("Enter a single enrollment token")
    else:
        url = manager_url(input(f"{host.name} Manager URL: "))
        value = f"ARCANE_MANAGER_API_URL='{url}'"

    # Publish once, passing the value on stdin to keep it out of commands and diffs.
    target = quote(path)
    command = f"""
set -eu
tmp=$(mktemp -- {target}.XXXXXXXX)
trap 'rm -f -- "$tmp"' EXIT
cat > "$tmp"
chmod {"0644" if token else "0600"} "$tmp"
ln -- "$tmp" {target}
"""
    ok, _ = host.run_shell_command(command, _stdin=value, _sudo=False)
    if not ok:
        raise DeployError(f"Could not create {path}")


@deploy("Bootstrap Arcane Agent")
def _bootstrap() -> None:
    home = host.get_fact(Home)
    if not home:
        raise DeployError("Could not resolve the SSH login home")
    if host.get_fact(Directory, path=f"{home}/compose/arcane-agent") is not None:
        raise DeployError("Migrate the existing ~/compose/arcane-agent directory first")

    directory = f"{home}/stacks/arcane-agent"
    project_directories = host.get_fact(
        Command,
        command=(
            "docker ps --all --filter label=com.docker.compose.project=arcane-agent "
            """--format '{{.Label "com.docker.compose.project.working_dir"}}'"""
        ),
    )
    for existing in (project_directories or "").splitlines():
        if existing == directory:
            continue
        # Resolve symlinks, but keep separate bind-mount paths distinct.
        canonical = host.get_fact(
            Command,
            command=(
                f"realpath -e -- {quote(existing)} {quote(directory)}"
                " 2>/dev/null || true"
            ),
        )
        paths = (canonical or "").splitlines()
        if len(paths) != 2 or paths[0] != paths[1]:
            raise DeployError(
                f"Arcane Agent already has a Compose project in {existing}"
            )

    for override in (
        "compose.override.yaml",
        "compose.override.yml",
        "docker-compose.override.yaml",
        "docker-compose.override.yml",
    ):
        path = f"{directory}/{override}"
        if host.get_fact(File, path=path) is not None:
            raise DeployError(
                f"Resolve the local Compose override before applying: {path}"
            )

    files.directory(
        name="Create the private Agent directory", path=directory, mode="0700"
    )
    for filename, token in ((".env", False), ("enrollment-token.txt", True)):
        path = f"{directory}/{filename}"
        info = host.get_fact(File, path=path)
        if info is False:
            raise DeployError(f"Expected a regular file at {path}")
        if info is None:
            python.call(
                name=f"Create {filename} on first install",
                function=create_input,
                path=path,
                token=token,
            )
        else:
            files.file(
                name=f"Set {filename} permissions",
                path=path,
                mode="0644" if token else "0600",
            )

    files.put(
        name="Install the Agent Compose definition",
        src=str(COMPOSE_FILE),
        dest=f"{directory}/compose.yaml",
        mode="0600",
    )
    docker.compose(
        name="Start Arcane Agent",
        project_directory=directory,
        files=f"{directory}/compose.yaml",
        remove_orphans=False,
    )


def install() -> None:
    _bootstrap(_sudo=False)
