#!/usr/bin/python3
"""Shape the single uplink used by the host's main routing table."""

import argparse
import json
import subprocess

HANDLE = "1a30:"
BYTES_PER_MBIT = 1_000_000 // 8


def json_output(*args):
    return json.loads(subprocess.check_output(args, text=True))


def default_uplink() -> str:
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


def install_token_bucket(interface: str, rate_mbit: int) -> None:
    # Allow one large offloaded packet or 10 ms of traffic, whichever is larger.
    burst_bytes = max(65_536, rate_mbit * BYTES_PER_MBIT // 100)

    target = ["dev", interface, "root", "handle", HANDLE]
    bucket = ["tbf", "rate", f"{rate_mbit}mbit", "burst", str(burst_bytes)]
    subprocess.run(
        ["tc", "qdisc", "replace", *target, *bucket, "latency", "50ms"], check=True
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mbit", type=int)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    if args.mbit <= 0:
        parser.error("rate must be positive")

    interface = default_uplink()
    qdiscs = json_output("tc", "-j", "-d", "qdisc", "show", "dev", interface)
    root = next((qdisc for qdisc in qdiscs if qdisc.get("root")), {})
    managed = root.get("kind") == "tbf" and root.get("handle") == HANDLE

    if args.check:
        rate_matches = root.get("options", {}).get("rate") == args.mbit * BYTES_PER_MBIT
        return 0 if managed and rate_matches else 1

    if not managed and root.get("handle", "0:") != "0:":
        raise SystemExit(
            f"Existing root qdisc on {interface} is not managed by homelab"
        )

    install_token_bucket(interface, args.mbit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
