"""Bind a quicknet round to a private GitHub branch creation event and verify it."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from experiments.build7.blind.verify_beacon import KEY, verify
from experiments.build7.receive_eight.draw import GENESIS, PERIOD, round_after


def bind(branch, commit):
    path = "repos/stephenebert/buscraft-asic/activity?per_page=100&ref=refs/heads/" + branch
    activities = json.loads(subprocess.check_output(["gh", "api", path], text=True))
    matches = [e for e in activities if e["after"] == commit
               and e["activity_type"] == "branch_creation" and e["ref"] == "refs/heads/" + branch]
    if len(matches) != 1:
        raise ValueError("branch creation event with expected commit is not visible")
    event = {k: matches[0][k] for k in ("id", "timestamp", "activity_type", "ref", "after")}
    rnd = round_after(event["timestamp"])
    epoch = GENESIS + PERIOD * (rnd - 1)
    while time.time() < epoch + 1:
        time.sleep(min(5, epoch + 1 - time.time()))
    urls = [f"https://{server}.drand.sh/v2/beacons/quicknet/rounds/{rnd}" for server in ("api", "api2")]
    replies = []
    for url in urls:
        with urlopen(Request(url, headers={"User-Agent": "quicknet-round-verifier/1.0"}), timeout=20) as f:
            replies.append(json.load(f))
    if any(int(reply["round"]) != rnd for reply in replies) or replies[0]["signature"] != replies[1]["signature"]:
        raise ValueError("beacons disagree")
    sig = replies[0]["signature"]
    if not verify(KEY, sig, rnd) or verify(KEY, sig, rnd + 1):
        raise ValueError("BLS verification/negative control failed")
    seed = sha256(bytes.fromhex(sig)).hexdigest()
    if any(reply.get("randomness", seed) != seed for reply in replies):
        raise ValueError("unexpected randomness digest")
    return {"registration": event, "round": rnd,
            "scheduled_utc": datetime.fromtimestamp(epoch, timezone.utc).isoformat(),
            "mirrors": dict(zip(urls, replies)), "seed": seed,
            "bls_verified": True, "adjacent_round_rejected": True}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("branch")
    ap.add_argument("commit")
    ap.add_argument("file", type=Path)
    args = ap.parse_args()
    receipt = bind(args.branch, args.commit)
    args.file.write_text(json.dumps(receipt, indent=2) + "\n")
    print(receipt["scheduled_utc"], receipt["round"])
