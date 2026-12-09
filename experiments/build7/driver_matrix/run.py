#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run each guest on a fresh frozen model. No expected replies enter QEMU."""
import argparse
import os
import json
import subprocess
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from experiments.build7.blind import run as base
from experiments.build7.census.bench import image
from firmware import DRIVERS, measurement, phases, profile, target, watcher
from guest import interactive


def compile_model(work, model):
    base.check_inputs()
    archive = Path(os.environ["B7_PHYSICAL"])
    base.require(base.digest(archive.read_bytes()) == base.FREEZE["physical_zip"], "physical archive")
    folder = work / model
    folder.mkdir(exist_ok=True)
    gates = model == "gates"
    base.extract_models(archive, folder, gates)
    paths = [folder / f for f in base.RAM]
    paths += ([folder / f for f in (*base.CELLS, base.NET)] if gates else
              [base.ROOT / "src" / f for f in base.RTL])
    subprocess.run(["iverilog","-g2012","-DFUNCTIONAL","-s","pins_tb",
                    "-I",base.LOADER.parent,"-I",base.ROOT/"src",
                    "-o",folder/"trial.vvp",*paths,HERE/"pins_tb.sv"],cwd=folder,check=True)


def trial(work, name, model, driver, nack):
    addr, _ = profile(driver)
    folder = work / name / model / f"{driver}-{nack}"
    folder.mkdir(parents=True, exist_ok=False)
    tx, watch = target(driver), watcher(driver)
    (folder/"target.hex").write_text(image(tx))
    (folder/"watch.hex").write_text(image(watch))
    seen = set()
    with (folder/"sim.log").open("w") as err, (folder/"exchanges.jsonl").open("w") as out:
        sim = subprocess.Popen(["vvp",work/model/"trial.vvp",f"+SIZE={len(tx)}",f"+WATCH={len(watch)}"],
                               cwd=folder,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,text=True)
        try:
            ready = sim.stdout.readline().strip()
            base.require(ready == f"READY {len(tx)} {len(watch)}", ready)
            print(ready, file=err, flush=True)

            def exchange(seq,p,data,n):
                mark = bool(p and measurement(driver,data,n) and p not in seen)
                if mark:
                    seen.add(p)
                print(seq,int(mark),addr,len(data),n,data.ljust(6,b"\0").hex(" "),file=sim.stdin,flush=True)
                line = sim.stdout.readline()
                base.require(line.startswith(f"RESULT {seq} "), f"driver={driver} seq={seq}: {line}")
                _, _, ns, status, *values = line.split()
                reply = None if status == "1" else bytes.fromhex("".join(values))
                base.require(len(values) == (n if status=="0" else 0) and status in ("0","1"), line)
                print(json.dumps(dict(seq=seq,phase=p,mark=mark,tx=data.hex(),n=n,ns=int(ns),
                                      rx=None if reply is None else reply.hex())),file=out,flush=True)
                return reply

            log = interactive(work,folder,driver,addr,len(phases(driver)),nack,exchange)
            print(*([0]*11),file=sim.stdin,flush=True)
            base.require(sim.wait(timeout=30)==0,"simulation exit")
            print(model, driver, nack, [line.split(" ms")[0] for line in log.splitlines()
                                        if "MATRIX_SAMPLE" in line], flush=True)
        finally:
            if sim.poll() is None:
                sim.kill()
                sim.wait()


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("work",type=Path)
    parser.add_argument("name")
    parser.add_argument("--drivers",nargs="+",choices=DRIVERS,default=DRIVERS)
    parser.add_argument("--models",nargs="+",choices=("rtl","gates"),default=["rtl","gates"])
    parser.add_argument("--reuse",action="store_true")
    parser.add_argument("--jobs",type=int,default=2)
    args=parser.parse_args()
    work=args.work.resolve()
    if not args.reuse:
        for model in args.models:
            compile_model(work,model)
    tasks=[(work,args.name,m,d,nack) for m in args.models for d in args.drivers
           for nack in ((121,6) if d in ("ds1621","lm77") else (121,))]
    with ThreadPoolExecutor(args.jobs) as pool:
        futures=[pool.submit(trial,*task) for task in tasks]
        for f in futures:
            f.result()
