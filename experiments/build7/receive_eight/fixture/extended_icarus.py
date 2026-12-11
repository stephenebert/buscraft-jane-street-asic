"""Run a separately scored, extended four-state routed replay with the original cell models."""
import argparse
import csv
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

from run import CELLS, HERE, MODEL_DIR, NET, NET_HASH, RAM, digest, parse_events, require, write_json

BUILD = HERE/"aux/native-four-state"
WALL_SECONDS = 3*60*60


def prepare(root, oss):
    inputs=json.loads((MODEL_DIR/"build.json").read_text())
    tb=HERE/"pins_tb.sv"
    loader=root/"experiments/hx711_timing/loader_tasks.vh"
    require(digest(tb.read_bytes())==inputs["testbench_sha256"],"primary fixture hash")
    require(digest(loader.read_bytes())==inputs["hardware_files_sha256"][loader.name],"loader hash")
    for name in (*RAM,*CELLS,NET):
        require(digest((MODEL_DIR/name).read_bytes())==inputs["hardware_files_sha256"][name],name)
    require(inputs["hardware_files_sha256"][NET]==NET_HASH,"routed netlist")
    BUILD.mkdir(parents=True,exist_ok=True)
    binary=BUILD/"gates.vvp"
    cmd=[str(oss/"iverilog"),"-g2012","-DFUNCTIONAL","-s","pins_tb","-I",str(loader.parent),
         "-o",str(binary),*(str(MODEL_DIR/name) for name in (*RAM,*CELLS,NET)),str(tb)]
    with (BUILD/"compile.log").open("w") as log:
        subprocess.run(cmd,check=True,stdout=log,stderr=subprocess.STDOUT)
    write_json(BUILD/"build.json",{
        "method":"native Icarus four-state, zero-delay, original IHP models, no aliases",
        "netlist_sha256":NET_HASH,"testbench_sha256":inputs["testbench_sha256"],
        "hardware_files_sha256":inputs["hardware_files_sha256"],"binary_sha256":digest(binary.read_bytes()),
        "vvp":str(oss/"vvp"), "vvp_sha256":digest((oss.parent/"libexec/vvp").read_bytes()),
        "iverilog_sha256":digest((oss.parent/"libexec/iverilog").read_bytes()),
        "version":subprocess.run([str(oss/"vvp"),"-V"],capture_output=True,text=True).stderr.splitlines()[0],
        "command":cmd,"sdf":False})


def checked_rows(path, expected_events):
    with path.open() as f:
        rows=[]
        observed=[]
        for row in csv.DictReader(f):
            ns=int(row["ns"])
            h,d,p,o,v=[int(row[k],16) for k in ("host","drive","pads","oe","out")]
            require(int(row["cycle"])==ns//20 and (not rows or ns>=rows[-1][0]),"timestamp")
            require(not (o&0xf0) and not ((h^v)&d&o) and p==((h&~o)|(v&o)), "physical pad resolution")
            if not observed or (h,d)!=observed[-1][1:]:
                require(ns%20==0,"peer phase changed")
                observed.append((ns//20,h,d))
            rows.append((ns,h,d,p,o,v))
    compressed=[v for i,v in enumerate(expected_events) if i==0 or expected_events[i-1][1:]!=v[1:]]
    require(rows and rows[0][0]==0 and rows[-1][0]==expected_events[-1][0]*20 and observed==compressed,
            "peer replay bounds or transitions")
    return rows


def execute(image, peer, output, binding, grader=None, metadata=None, primary=None):
    compile_info=json.loads((BUILD/"build.json").read_text())
    binary=BUILD/"gates.vvp"
    require(digest(binary.read_bytes())==compile_info["binary_sha256"], "native simulation executable")
    require(compile_info["netlist_sha256"]==NET_HASH,"wrong netlist")
    runtime=Path(compile_info["vvp"])
    require(digest((runtime.parent.parent/"libexec/vvp").read_bytes())==compile_info["vvp_sha256"],"runtime changed")
    words=image.decode("ascii").splitlines()
    require(1<=len(words)<=512 and all(re.fullmatch(r"[0-9A-Fa-f]{1,4}",w) for w in words),"image words")
    events=parse_events(peer.decode("ascii"))
    output.mkdir(parents=True,exist_ok=False)
    (output/"host.txt").write_bytes(peer)
    (output/"image.hex").write_bytes(image)
    receipt={"status":"running","primary_trial":False,"supplementary":True,"wall_limit_seconds":WALL_SECONDS,
             "clock_hz":50_000_000,"sdf":False,"model":"gates","four_state":True,"reset_alias":False,
             "image_sha256":digest(image),"peer_sha256":digest(peer),"words":len(words),"end_cycle":events[-1][0],
             "netlist_sha256":NET_HASH,"compile_receipt_sha256":digest((BUILD/"build.json").read_bytes()),
             "binding":binding,"started_utc":datetime.now(timezone.utc).isoformat()}
    record=output/"supplement.json"
    write_json(record,receipt)
    start=time.monotonic()
    try:
        with (output/"simulation.log").open("w") as log:
            subprocess.run([str(runtime),"-i",str(binary),f"+SIZE={len(words)}"],cwd=output,stdout=log,
                           stderr=subprocess.STDOUT,timeout=WALL_SECONDS,check=True)
        log_text=(output/"simulation.log").read_text()
        require(f"verified_words={len(words)} arms=1 engine=0" in log_text,"missing public loader verification")
        require(f"capture_complete cycles={events[-1][0]} " in log_text,"incomplete capture")
        pin_path=output/"pins.csv"
        rows=checked_rows(pin_path,events)
        receipt.update(status="capture-complete",upload_verified=True,pins_sha256=digest(pin_path.read_bytes()),
                       rows=len(rows))
        if primary and (primary/"rtl/receipt.json").is_file():
            baseline=json.loads((primary/"rtl/receipt.json").read_text())
            if baseline.get("status")=="capture-complete":
                require(baseline["image_sha256"]==digest(image) and baseline["peer_sha256"]==digest(peer),
                        "primary inputs mismatch")
                receipt["rtl_pins_identical"]=pin_path.read_bytes()==(primary/"rtl/pins.csv").read_bytes()
        if grader:
            try:
                receipt["observations"]=grader.check(rows,metadata)
                stripped=[(ns,h,d,h,0,0) for ns,h,d,p,o,v in rows]
                checks={}
                for k,data,expect in (("changed_expected",rows,grader.wrong(metadata)),("missing_response",stripped,metadata)):
                    try:
                        grader.check(data,expect)
                    except (ValueError,AssertionError) as err:
                        checks[k]={"rejected":True,"reason":str(err)}
                    else:
                        checks[k]={"rejected":False}
                receipt["negative_controls"]=checks
                receipt["supplementary_verdict"]="passed" if all(r["rejected"] for r in checks.values()) else "checker-control-error"
            except (ValueError,AssertionError) as err:
                receipt.update(supplementary_verdict="failed",reason=str(err))
    except Exception as exc:
        receipt.update(status="timeout" if isinstance(exc,subprocess.TimeoutExpired) else "error",reason=str(exc))
        raise
    finally:
        logpath=output/"simulation.log"
        if logpath.exists():
            receipt["upload_verified"]=f"verified_words={len(words)} arms=1 engine=0" in logpath.read_text()
        receipt.update(elapsed_wall_seconds=round(time.monotonic()-start,3),finished_utc=datetime.now(timezone.utc).isoformat())
        write_json(record,receipt)


def dali_locked(repo, primary, out):
    rel=Path("experiments/build7/receive_eight")
    folder=repo/rel
    beacon=json.loads((folder/"input-draw.json").read_text())
    require(beacon["bls_verified"] and beacon["adjacent_round_rejected"],"unverified second beacon")
    commit=beacon["registration"]["after"]
    require(beacon["registration"]["ref"]=="refs/heads/trial/receive-respond-lock-20261211","wrong lock event")
    key=rel/"handins/dali/image.hex"
    locked=subprocess.check_output(["git","-C",str(repo),"show",f"{commit}:{key}"])
    require((repo/key).read_bytes()==locked,"working hand-in differs from registered bytes")
    require(digest(locked)==json.loads((folder/"handins/dali/receipt.json").read_text())["files"]["image.hex"],
            "hand-in digest")
    sys.path.insert(0,str(repo))
    module=importlib.import_module("experiments.build7.receive_eight.profiles.dali")
    trial=importlib.import_module("experiments.build7.receive_eight.trial")
    vals,phase=trial.parameters(bytes.fromhex(beacon["seed"]),"dali")
    events,meta=module.make(vals,phase)
    seeded="".join(f"{t} {h:02x} {d:02x}\n" for t,h,d in events).encode()
    require((primary/"host.txt").read_bytes()==seeded,"primary peer differs from registered seed")
    bind={"lock_commit":commit,"second_beacon_round":beacon["round"],"grader_sha256":digest(Path(module.__file__).read_bytes())}
    execute(locked,seeded,out,bind,module,meta,primary)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    sub=ap.add_subparsers(dest="action",required=True)
    p=sub.add_parser("prepare")
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--oss-bin",type=Path,required=True)
    p=sub.add_parser("dali")
    p.add_argument("--repo",type=Path,required=True)
    p.add_argument("--primary",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p=sub.add_parser("practice")
    p.add_argument("--image",type=Path,required=True)
    p.add_argument("--peer",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args=ap.parse_args()
    if args.action=="prepare":
        prepare(args.source.resolve(),args.oss_bin.resolve())
    elif args.action=="dali":
        dali_locked(args.repo.resolve(),args.primary.resolve(),args.out.resolve())
    else:
        execute(args.image.read_bytes(),args.peer.read_bytes(),args.out.resolve(),{"practice":True})
