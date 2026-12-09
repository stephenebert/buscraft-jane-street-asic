# SPDX-License-Identifier: Apache-2.0
"""Commit locally to every image before learning the two wire values."""

from datetime import datetime, timezone
from hashlib import sha256
from itertools import count
import json
from pathlib import Path
import subprocess
import time

from .bench import ROLES, base, build, image
from ..census import draw
from ..census.external import inventory

HERE = Path(__file__).resolve().parent
OUT = base.ROOT / "results/build7/live_data"
EPOCH = 1692803367
SERVERS = ("api.drand.sh", "api2.drand.sh")


def read(path):
    return json.loads(path.read_text())


def signature_record():
    base.check_inputs()
    paths = [
        HERE / n
        for n in (
            "PLAN.md",
            "bench.py",
            "lock.py",
            "trial.py",
            "group_a.py",
            "group_b.py",
            "group_c.py",
        )
    ]
    paths += [
        draw.HERE / n
        for n in (
            "roles.tsv",
            "run.py",
            "grade.py",
            "bench.py",
            "interface.py",
            "draw.py",
            "beacon.json",
            "external/inventory.json",
            "external/runner.py",
            "external/inventory.py",
            "schedule.json",
            "returning.tsv",
        )
    ]
    paths += [
        base.HERE / "pins_tb.sv",
        base.LOADER,
        base.HERE / "run.py",
        base.HERE / "verify_beacon.py",
    ]
    paths += [draw.HERE / (role + ".py") for role in ROLES]
    return {str(p.relative_to(base.ROOT)): base.digest(p.read_bytes()) for p in paths}


def images():
    records = {}
    for role in ROLES:
        try:
            words, end, _ = build(role)
            records[role] = dict(
                words=len(words), end_ns=end, sha256=base.digest(image(words).encode())
            )
        except (NotImplementedError, ValueError) as err:
            records[role] = dict(unsupported=str(err))
    return records


def seal():
    hashes, programs = signature_record(), images()
    assert sum("words" in programs[r] for r in ROLES[:10]) >= 5
    stamp = time.time_ns()
    # The first round at or after stamp + 60 seconds, including fractional seconds.
    n = number(stamp)
    locked = dict(
        local_time_ns=stamp,
        utc=datetime.fromtimestamp(stamp / 1e9, timezone.utc).isoformat(),
        round=n,
        roles=ROLES,
        sources=hashes,
        netlist=base.FREEZE["netlist"],
        decoder_image=inventory.image(),
        programs=programs,
    )
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "lock.json").open("x") as f:
        json.dump(locked, f, indent=2, sort_keys=True)
        f.write("\n")
    print("LOCK", n, locked["utc"], base.digest((OUT / "lock.json").read_bytes()))


def number(stamp):
    return 1 + (stamp + (60 - EPOCH) * 10**9 + 3 * 10**9 - 1) // (3 * 10**9)


def fetch():
    n = read(OUT / "lock.json")["round"]
    time.sleep(max(0, EPOCH + (n - 1) * 3 + 2 - time.time()))
    replies = {}
    for domain in SERVERS:
        url = f"https://{domain}/v2/beacons/quicknet/rounds/{n}"
        replies[domain] = json.loads(
            subprocess.check_output(
                [
                    "curl",
                    "-fsS",
                    "--max-time",
                    "10",
                    "--retry",
                    "8",
                    "--retry-all-errors",
                    url,
                ]
            )
        )
    with (OUT / "beacon.json").open("x") as f:
        json.dump(replies, f, indent=2, sort_keys=True)
        f.write("\n")
    print("Signed input seed", validate(True).hex())


def validate(pairing=False):
    lock = read(OUT / "lock.json")
    n = number(lock["local_time_ns"])
    base.require(
        n == lock["round"] and lock["netlist"] == base.FREEZE["netlist"],
        "round or netlist",
    )
    base.require(
        lock["sources"] == signature_record() and lock["programs"] == images(),
        "hand-ins",
    )
    base.require(draw.verify(pairing)[:30] == lock["roles"] == ROLES, "draw order")
    replies = read(OUT / "beacon.json")
    sig = replies[SERVERS[0]]["signature"]
    seed = sha256(bytes.fromhex(sig)).digest()
    base.require(
        set(replies) == set(SERVERS)
        and len(sig) == 96
        and all(
            v["round"] == n
            and v["signature"] == sig
            and v.get("randomness", seed.hex()) == seed.hex()
            for v in replies.values()
        ),
        "beacon mismatch",
    )
    if pairing:
        from ..blind.verify_beacon import KEY, verify

        base.require(
            verify(KEY, sig, n) and not verify(KEY, sig, n + 1), "bad signature"
        )
    return seed


def values(seed, role):
    first = None
    for counter in count():
        key = seed + b":" + role.encode("ascii") + counter.to_bytes(4, "big")
        for x in sha256(key).digest():
            if first is None:
                first = x
            elif all(x % m != first % m for m in (8, 10, 16, 61, 64)):
                return (first, x)


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("seal", "fetch"))
    {"seal": seal, "fetch": fetch}[p.parse_args().action]()
