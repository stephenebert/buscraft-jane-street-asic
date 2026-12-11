"""Make public or held-out peer stimuli and grade saved external pin histories."""
import argparse
from copy import deepcopy
from hashlib import sha256
import importlib
import json
from pathlib import Path
import sys

from .grade import read_trace
from .trial import HERE, PUBLIC_SEED, parameters, sample, task_rows


def dump(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def roles():
    record = json.loads((HERE / "role-draw.json").read_text())
    return sample(bytes.fromhex(record["seed"]))


def profile(role):
    if role not in roles():
        raise ValueError("role not selected")
    return importlib.import_module(".profiles." + role, __package__)


def make(role, seed, out):
    mod = profile(role)
    values, phase = parameters(seed, role)
    points, meta = mod.make(values, phase)
    if not points or points[0][0] != 0 or len(points) < 2:
        raise ValueError("missing peer startup or end")
    if any(x[0] >= y[0] for x,y in zip(points, points[1:])):
        raise ValueError("peer times must increase")
    if any(not (0 <= host < 256 and 0 <= drive < 256) for _,host,drive in points):
        raise ValueError("peer values out of range")
    out.mkdir(parents=True, exist_ok=True)
    (out/"public.host" if seed == PUBLIC_SEED else out/"host.txt").write_text(
        "".join(f"{cycle} {host:02x} {drive:02x}\n" for cycle, host, drive in points))
    dump(out/("example.json" if seed == PUBLIC_SEED else "expect.json"),
         {"role":role,"values":values,"phase":phase,"metadata":meta})
    return meta


def verify_one(role, folder, meta):
    log = folder/"simulation.log"
    entry = {"execution_log": log.read_text().splitlines()[-4:] if log.exists() else []}
    if not (folder/"receipt.json").exists():
        entry["outcome"] = "simulation incomplete"
        return entry
    rec = json.loads((folder/"receipt.json").read_text())
    entry["simulation"] = rec
    if rec.get("status") != "capture-complete":
        entry["outcome"] = rec.get("status", "simulation incomplete")
        return entry
    if not (folder/"pins.csv").is_file() or digest(folder/"pins.csv") != rec["pins_sha256"]:
        raise ValueError("capture differs from simulator receipt")
    if rec["peer_sha256"] != digest(folder.parent/"host.txt") or rec["image_sha256"] != digest(HERE/"handins"/role/"image.hex"):
        raise ValueError("wrong peer or hand-in in simulator receipt")
    mod = profile(role)
    rows = read_trace(folder/"pins.csv")
    try:
        entry["observed"] = mod.check(rows, deepcopy(meta))
    except (ValueError, AssertionError) as err:
        entry.update(outcome="failed", reason=str(err))
        return entry
    stripped = [(ns,h,d,h,0,0) for ns,h,d,p,o,v in rows]
    controls = {}
    for name, trace, plan in (("changed_expected_data",rows,mod.wrong(deepcopy(meta))),
                              ("all_dut_replies_removed",stripped,meta)):
        try:
            mod.check(trace, deepcopy(plan))
        except (ValueError, AssertionError) as err:
            controls[name] = {"rejected":True,"reason":str(err)}
        else:
            controls[name] = {"rejected":False}
    entry["controls"] = controls
    entry["outcome"] = "pass" if all(c["rejected"] for c in controls.values()) else "checker control failed"
    return entry


def grade(role, folder):
    rec = json.loads((HERE/"handins"/role/"receipt.json").read_text())
    result = {"role":role,"kind":task_rows()[role]["kind"],"words":rec.get("words")}
    if not result["words"]:
        result.update(outcome="no executable hand-in")
        return result
    meta = json.loads((folder/"expect.json").read_text())["metadata"]
    entries = {model:verify_one(role,folder/model,meta) for model in ("rtl","gates")}
    traces = [folder/k/"pins.csv" for k in entries]
    match = all(p.is_file() for p in traces) and traces[0].read_bytes() == traces[1].read_bytes()
    passed = all(v["outcome"]=="pass" for v in entries.values()) and match
    result.update(outcome="pass" if passed else "did not pass",models=entries,pin_traces_identical=match)
    return result


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action",choices=("list","public","hidden","grade"))
    ap.add_argument("role",nargs="?")
    ap.add_argument("directory",nargs="?",type=Path)
    a=ap.parse_args()
    if a.action=="list":
        print("\n".join(roles()))
    elif a.action=="grade":
        dump(a.directory/"result.json",grade(a.role,a.directory))
    else:
        seed = PUBLIC_SEED if a.action=="public" else bytes.fromhex(json.loads((HERE/"input-draw.json").read_text())["seed"])
        make(a.role,seed,a.directory)

if __name__=="__main__":
    main()
