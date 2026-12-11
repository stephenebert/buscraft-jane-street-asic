"""Verify the archived signed rounds and the local git trees they committed to."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from datetime import datetime

from experiments.build7.blind.verify_beacon import KEY, verify
from .draw import GENESIS, PERIOD, round_after
from .trial import HERE, task_rows, sample

ROOT = HERE.parents[2]


def git(*args):
    return subprocess.check_output(["git","-C",str(ROOT),*args])


def read_receipt(name, expected_branch):
    data=json.loads((HERE/name).read_text())
    event=data["registration"]
    number=round_after(event["timestamp"])
    assert event["ref"]=="refs/heads/"+expected_branch and event["activity_type"]=="branch_creation"
    assert number==data["round"] and GENESIS+(number-1)*PERIOD==int(datetime.fromisoformat(data["scheduled_utc"]).timestamp())
    replies=list(data["mirrors"].values())
    assert len(replies)==2 and replies[0]["signature"]==replies[1]["signature"] and all(r["round"]==number for r in replies)
    signature=replies[0]["signature"]
    assert verify(KEY,signature,number) and not verify(KEY,signature,number+1)
    assert sha256(bytes.fromhex(signature)).hexdigest()==data["seed"]
    for key in ("PLAN.md","tasks.tsv","ledger.tsv","draw.py"):
        assert git("show",f"{event['after']}:experiments/build7/receive_eight/{key}")== (HERE/key).read_bytes()
    return data


def main():
    draw=read_receipt("role-draw.json","trial/receive-respond-20261211")
    hidden=read_receipt("input-draw.json","trial/receive-respond-lock-20261211")
    roles=sample(bytes.fromhex(draw["seed"]))
    assert datetime.fromisoformat(draw["scheduled_utc"])<datetime.fromisoformat(hidden["registration"]["timestamp"].replace("Z","+00:00"))
    lock=hidden["registration"]["after"]
    names=[p.name for p in (HERE/"handins").iterdir() if p.is_dir()]
    assert set(names)==set(roles) and len(roles)==8
    for role in roles:
        for p in (HERE/"handins"/role).iterdir():
            assert git("show",f"{lock}:{p.relative_to(ROOT)}")==p.read_bytes()
    print("Verified both quicknet signatures, adjacent-round controls, original pool and locked hand-ins.")
    print(", ".join(roles))


if __name__=="__main__":
    main()
