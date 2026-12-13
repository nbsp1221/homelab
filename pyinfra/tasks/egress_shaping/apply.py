#!/usr/bin/python3
"""Apply the monthly TX policy on the host's default uplink."""

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

POLICY = Path("/etc/homelab-egress-qos.json")
HANDLE = "1a30:"
BYTES_PER_MBIT = 1_000_000 // 8
FALLBACK_MBIT = 2
MAX_AGE_SECONDS = 180


def validate_policy(policy):
    if not isinstance(policy, list):
        raise ValueError("Expected a list of egress tiers")
    previous = -1
    for tier in policy:
        if not isinstance(tier, dict) or set(tier) != {"after_tb", "rate_mbit"}:
            raise ValueError("Each tier needs after_tb and rate_mbit")
        threshold = tier["after_tb"]
        rate = tier["rate_mbit"]
        if type(threshold) is not int or threshold <= previous:
            raise ValueError("after_tb must be a strictly increasing integer")
        if previous == -1 and threshold != 0:
            raise ValueError("Start the policy at zero TB")
        if rate is not None and (type(rate) is not int or rate <= 0):
            raise ValueError("rate_mbit must be a positive integer or null")
        previous = threshold


def json_output(*args):
    return json.loads(subprocess.check_output(args, text=True, timeout=10))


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


def monthly_tx_bytes(interface, now):
    subprocess.run(
        ["systemctl", "is-active", "--quiet", "vnstat"], check=True, timeout=5
    )
    data = json_output("vnstat", "-i", interface, "--json", "m", "1")
    stats = data["interfaces"][0]
    if stats["name"] != interface:
        raise ValueError("Unexpected vnStat interface")
    age = now.timestamp() - stats["updated"]["timestamp"]
    if not 0 <= age <= MAX_AGE_SECONDS:
        raise ValueError(f"Stale vnStat sample (age {age:.0f}s)")
    traffic = stats["traffic"]
    # A new vnStat database has no monthly row until the first sample.
    if traffic["month"] == []:
        if traffic["total"]["tx"] == 0:
            return 0
        raise ValueError("Missing monthly TX history")
    month = traffic["month"][-1]
    date = month["date"]
    if (date["year"], date["month"]) != (now.year, now.month):
        raise ValueError("Missing current UTC month")
    tx = month["tx"]
    if type(tx) is not int or tx < 0:
        raise ValueError("Invalid TX byte count")
    return tx


def target_rate(interface):
    try:
        policy = json.loads(POLICY.read_text())
        validate_policy(policy)
        if not policy:
            return None
        if len(policy) == 1:
            return policy[0]["rate_mbit"]
        used = monthly_tx_bytes(interface, datetime.now(UTC))
        return next(
            t["rate_mbit"] for t in reversed(policy) if used >= t["after_tb"] * 10**12
        )
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        subprocess.SubprocessError,
    ) as error:
        print(f"Using {FALLBACK_MBIT} Mbit/s fallback: {error}", file=sys.stderr)
        return FALLBACK_MBIT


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
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    interface = default_uplink()
    rate = target_rate(interface)
    qdiscs = json_output("tc", "-j", "-d", "qdisc", "show", "dev", interface)
    root = next((qdisc for qdisc in qdiscs if qdisc.get("root")), {})
    managed = root.get("kind") == "tbf" and root.get("handle") == HANDLE
    if not managed and root.get("handle", "0:") != "0:":
        raise SystemExit(
            f"Existing root qdisc on {interface} is not managed by homelab"
        )

    current = root["options"]["rate"] if managed else None
    if current == (None if rate is None else rate * BYTES_PER_MBIT):
        return 0
    if args.check:
        return 1

    if rate is None:
        subprocess.run(
            ["tc", "qdisc", "del", "dev", interface, "root", "handle", HANDLE],
            check=True,
        )
    else:
        install_token_bucket(interface, rate)
    limit = "unlimited" if rate is None else f"{rate} Mbit/s"
    print(f"{interface} egress: {limit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
