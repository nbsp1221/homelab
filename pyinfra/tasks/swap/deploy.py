import json
import re
from io import StringIO
from pathlib import Path
from shlex import join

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


def _use_existing_swap(
    path: str,
    expected_bytes: int,
    active: dict[str, int],
    persistent: list[tuple[str, str]],
) -> bool:
    """Reuse a single correctly sized disk swap configured to start at boot."""
    sources = set(active) | {source for source, _ in persistent}
    if active:
        # swapon reports usable bytes, excluding the swap header page.
        page_size = int(host.get_fact(Command, command="getconf PAGESIZE"))
        for source, usable in active.items():
            if usable + page_size != expected_bytes:
                raise DeployError(
                    f"Existing swap differs at {source}: {usable} usable bytes "
                    f"plus a {page_size}-byte header; expected {expected_bytes} bytes"
                )

    if sources.issubset({path}):
        return False

    if len(sources) == 1 and len(persistent) == 1:
        source, options = persistent[0]
        if (
            source in active
            and not source.startswith("/dev/zram")
            and "noauto" not in options.split(",")
        ):
            return True

    raise DeployError(
        f"Existing swap differs from the requested disk swap ({expected_bytes} bytes). "
        f"Active devices and usable bytes: {active}. fstab entries: {persistent}."
    )


def _configure_disk_swap() -> None:
    path = validate_path(host.data.swap_path)
    size_mb = host.data.swap_size_mb
    expected_bytes = swap_size_bytes(size_mb)
    devices = host.get_fact(
        Command, command="swapon --show=NAME,SIZE --bytes --noheadings --raw"
    )
    active = {}
    for entry in (devices or "").splitlines():
        source, size = entry.rsplit(maxsplit=1)
        active[source] = int(size)

    entries = host.get_fact(
        Command,
        command=(
            "findmnt --fstab --evaluate --types swap --json "
            "--output SOURCE,OPTIONS || test $? -eq 1"
        ),
    )
    persistent = []
    for entry in json.loads(entries)["filesystems"] if entries else []:
        if not entry["source"]:
            raise DeployError("Cannot resolve an existing swap source in /etc/fstab")
        persistent.append((entry["source"], entry["options"] or ""))
    if _use_existing_swap(path, expected_bytes, active, persistent):
        return

    exists = _existing_swap_is_valid(path, expected_bytes)
    fstab_pattern = rf"^[[:space:]]*{re.escape(path)}[[:space:]].*$"
    fstab_lines = host.get_fact(
        FindInFile,
        path="/etc/fstab",
        pattern=fstab_pattern,
        extended_regex=True,
    )
    if fstab_lines and (
        len(fstab_lines) != 1 or fstab_lines[0].split()[2:3] != ["swap"]
    ):
        raise DeployError(f"Conflicting fstab entries for {path}: {fstab_lines}")

    if not exists:
        parent = Path(path).parent
        filesystem = host.get_fact(Command, command=f"findmnt -n -o FSTYPE -T {parent}")
        if filesystem not in {"ext4", "xfs"}:
            raise DeployError(
                f"Cannot create {path} on {filesystem}; expected ext4 or XFS"
            )
        free_bytes = host.get_fact(
            Command, command=f"df -B1 --output=avail {parent} | tail -1"
        )
        if int(free_bytes) < expected_bytes:
            raise DeployError(
                f"Insufficient disk space for {size_mb} MiB swap at {path}"
            )
        script = Path(__file__).with_name("create.sh").read_text()
        server.shell(
            name="Create and initialize the swap file before publishing it",
            commands=join(["sh", "-c", script, "create.sh", path, str(size_mb)]),
        )

    files.file(
        name="Secure the swap file",
        path=path,
        user="root",
        group="root",
        mode="0600",
    )
    if path not in active:
        server.shell(name="Activate the swap file", commands=f"/sbin/swapon {path}")

    files.line(
        name="Persist the swap file",
        path="/etc/fstab",
        line=fstab_pattern,
        replace=canonical_fstab_entry(path),
        backup=True,
        ensure_newline=True,
        extended_regex=True,
    )


def _configure_zswap(enabled: bool) -> None:
    if type(enabled) is not bool:
        raise ValueError("zswap_enabled must be a boolean")
    parameter = "/sys/module/zswap/parameters/enabled"
    current = host.get_fact(Command, command=f"cat {parameter} 2>/dev/null || true")
    if current not in {"Y", "N"}:
        raise DeployError(
            f"Cannot manage zswap: kernel parameter {parameter} unavailable"
        )

    target = "Y" if enabled else "N"
    rule = "/etc/tmpfiles.d/homelab-zswap.conf"
    files.put(
        name="Persist zswap at boot",
        src=StringIO(f"w {parameter} - - - - {target}\n"),
        dest=rule,
        mode="0644",
        user="root",
        group="root",
    )
    if current != target:
        server.shell(
            name="Apply zswap setting", commands=f"systemd-tmpfiles --create {rule}"
        )


@deploy("Configure swap file")
def configure_swap() -> None:
    _configure_disk_swap()
    enabled = host.data.get("zswap_enabled")
    if enabled is not None:
        _configure_zswap(enabled)
