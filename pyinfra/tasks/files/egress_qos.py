#!/usr/bin/python3
"""Shape the single uplink used by the host's main routing table."""

import argparse
import json
import subprocess

HANDLE = "1a30:"


def json_output(*args):
    return json.loads(subprocess.check_output(args, text=True))


def uplink() -> str:
    devices = set()
    for family in ("-4", "-6"):
        routes = json_output(
            "ip", "-j", family, "route", "show", "table", "main", "default"
        )
        for route in routes:
            if not route.get("dev"):
                raise SystemExit("Default route has no single output device")
            devices.add(route["dev"])
    if len(devices) != 1:
        raise SystemExit(f"Expected a single default uplink; found {sorted(devices)}")
    return devices.pop()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mbit", type=int)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.mbit <= 0:
        parser.error("rate must be positive")

    dev = uplink()
    qdiscs = json_output("tc", "-j", "-d", "qdisc", "show", "dev", dev)
    root = next((q for q in qdiscs if q.get("root")), {})
    owned = root.get("handle") == HANDLE and root.get("kind") == "tbf"
    # tc reports the configured rate in bytes per second.
    bytes_per_second = args.mbit * 1_000_000 // 8
    if args.check:
        return 0 if owned and root["options"]["rate"] == bytes_per_second else 1
    if root.get("handle", "0:") != "0:" and not owned:
        raise SystemExit(f"Existing root qdisc on {dev} is not managed by homelab")

    # Allow one large offloaded packet or 10 ms of traffic, whichever is larger.
    burst = max(65_536, bytes_per_second // 100)
    subprocess.run(
        [
            "tc",
            "qdisc",
            "replace",
            "dev",
            dev,
            "root",
            "handle",
            HANDLE,
            "tbf",
            "rate",
            f"{args.mbit}mbit",
            "burst",
            str(burst),
            "latency",
            "50ms",
        ],
        check=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
