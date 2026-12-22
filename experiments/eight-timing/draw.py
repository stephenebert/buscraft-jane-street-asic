# SPDX-License-Identifier: Apache-2.0
"""Select one committed schedule and phase for each unchanged image."""

from datetime import datetime, timezone
import argparse
import json
import sys
import time
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen
from forecast import ENGINES, HERE, N, check

BRANCH = "codex/eight-timing-20261222"
GENESIS, PERIOD, LEAD = 1692803367, 3, 120
MIRRORS = ["api.drand.sh", "api2.drand.sh"]


def schedule(e):
    check(
        e["ref"] == "refs/heads/" + BRANCH and e["activity_type"] == "branch_creation",
        "wrong registration event",
    )
    epoch = int(
        datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).timestamp()
    )
    rnd = 1 + (epoch + LEAD - GENESIS + PERIOD - 1) // PERIOD
    return rnd, GENESIS + (rnd - 1) * PERIOD


def sample(seed):
    # Uniform over independent 6-bit schedule IDs and 12-bit launch offsets.
    check(N == 64 and len(seed) == 32, "wrong parameters")
    result = {}
    for role, engine in ENGINES.items():
        d = sha256(
            b"eight-timing/v1/select/" + role.encode("ascii") + b"\0" + seed
        ).digest()
        index = d[0] & 63
        delay_ps = 17952 + (int.from_bytes(d[1:3], "big") & 4095)
        result[role] = dict(engine=engine, index=index, delay_ps=delay_ps)
    return result


def verify(event, replies, repo):
    sys.path.insert(0, str(repo.resolve()))
    from experiments.build7.blind.verify_beacon import verify, KEY

    rnd, epoch = schedule(event)
    check(sorted(replies) == sorted(MIRRORS), "need two mirrors")
    check(all(int(a["round"]) == rnd for a in replies.values()), "wrong round")
    sigs = {a["signature"] for a in replies.values()}
    check(len(sigs) == 1, "signature disagreement")
    sig = sigs.pop()
    check(
        verify(KEY, sig, rnd) and not verify(KEY, sig, rnd + 1),
        "signature or adjacent round control",
    )
    seed = sha256(bytes.fromhex(sig)).digest()
    check(
        all(a.get("randomness", seed.hex()) == seed.hex() for a in replies.values()),
        "seed",
    )
    return dict(
        event=event,
        round=rnd,
        scheduled_utc=datetime.fromtimestamp(epoch, timezone.utc).isoformat(),
        mirrors=replies,
        seed=seed.hex(),
        selection=sample(seed),
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--repo", type=Path, default=HERE.parents[1])
    p.add_argument("--event", type=Path)
    p.add_argument("--receipt", type=Path, required=True)
    a = p.parse_args()
    if a.event:
        ev = json.loads(a.event.read_text())
        rnd, epoch = schedule(ev)
        print(
            "Committed at",
            ev["timestamp"],
            "round",
            rnd,
            "due",
            datetime.fromtimestamp(epoch, timezone.utc),
            flush=True,
        )
        time.sleep(max(0, epoch + 1 - time.time()))
        replies = {}
        for hostname in MIRRORS:
            url = f"https://{hostname}/v2/beacons/quicknet/rounds/{rnd}"
            for attempt in range(6):
                try:
                    with urlopen(url, timeout=20) as f:
                        replies[hostname] = json.load(f)
                    break
                except OSError:
                    if attempt == 5:
                        raise
                    time.sleep(4)
        receipt = verify(ev, replies, a.repo)
        with a.receipt.open("x") as f:
            json.dump(receipt, f, indent=2, sort_keys=True)
            f.write("\n")
    else:
        receipt = json.loads(a.receipt.read_text())
        check(
            verify(receipt["event"], receipt["mirrors"], a.repo) == receipt,
            "draw changed",
        )
    print(json.dumps(receipt["selection"], indent=2))


if __name__ == "__main__":
    main()
