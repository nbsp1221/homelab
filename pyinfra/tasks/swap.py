import re
from pathlib import Path

from pyinfra import host
from pyinfra.api import deploy
from pyinfra.api.exceptions import DeployError
from pyinfra.facts.files import File, FindInFile
from pyinfra.facts.server import Command
from pyinfra.operations import files, server


def validate_path(path: str) -> str:
    if path == "/" or not re.fullmatch(r"/[A-Za-z0-9._/-]+", path):
        raise ValueError("Swap path must be a simple absolute POSIX path")
    return path


def swap_size_bytes(size_mb: int) -> int:
    if type(size_mb) is not int or size_mb <= 0:
        raise ValueError("Swap size must be a positive integer in MiB")
    return size_mb * 1024 * 1024


def canonical_fstab_entry(path: str) -> str:
    return f"{validate_path(path)} none swap sw 0 0"


def _existing_swap_is_valid(path: str, expected_bytes: int) -> bool:
    swap_file = host.get_fact(File, path=path)
    if swap_file is None:
        return False
    if swap_file is False:
        raise DeployError(f"{path} exists but is not a regular file")
    if swap_file["size"] != expected_bytes:
        raise DeployError(
            f"{path} is {swap_file['size']} bytes; expected {expected_bytes}"
        )

    signature = host.get_fact(
        Command,
        command=f"/usr/sbin/blkid -p -s TYPE -o value {path} || true",
        _sudo=True,
    )
    if (signature or "").strip() != "swap":
        raise DeployError(f"{path} does not contain a swap signature")

    return True


@deploy("Configure swap file")
def configure_swap() -> None:
    path = validate_path(host.data.swap_path)
    size_mb = host.data.swap_size_mb
    exists = _existing_swap_is_valid(path, swap_size_bytes(size_mb))

    fstab_pattern = rf"^[[:space:]]*{re.escape(path)}[[:space:]].*$"
    fstab_lines = host.get_fact(
        FindInFile,
        path="/etc/fstab",
        pattern=fstab_pattern,
        extended_regex=True,
    )
    if fstab_lines and len(fstab_lines) > 1:
        raise DeployError(f"Multiple fstab entries exist for {path}")

    if not exists:
        server.script(
            name="Create and initialize the swap file before publishing it",
            src=str(Path(__file__).parent / "files" / "create-swap.sh"),
            args=(path, str(size_mb)),
        )

    files.file(
        name="Secure the swap file",
        path=path,
        user="root",
        group="root",
        mode="0600",
    )

    files.line(
        name="Persist the swap file",
        path="/etc/fstab",
        line=fstab_pattern,
        replace=canonical_fstab_entry(path),
        backup=True,
        ensure_newline=True,
        extended_regex=True,
    )

    active_swaps = host.get_fact(
        Command, command="/sbin/swapon --show=NAME --noheadings --raw"
    )
    if path not in (active_swaps or "").splitlines():
        server.shell(
            name="Activate the swap file",
            commands=f"/sbin/swapon {path}",
        )
