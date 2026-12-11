"""Compile and run the frozen chip in an isolated local Icarus container."""
import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import time
import zipfile

HERE = Path(__file__).resolve().parent
MODEL_DIR = HERE / "compiled"
IMAGE = os.environ.get("BUSCRAFT_SIMULATOR", "buscraft40-reviewer:cb97d51a1b95")
ICARUS = "/opt/oss-cad-suite/bin/"
RTL = ("flex_core.v", "flex_loader.v", "shared_sram.v", "flex_top_6.v")
RAM = ("RM_IHPSG13_1P_core_behavioral_bm_bist.v", "RM_IHPSG13_1P_512x16_c2_bm_bist.v")
CELLS = ("sg13cmos5l_udp.v", "sg13cmos5l_stdcell.v")
NET = "tt_um_stephen_ebert_flex6.nl.v"
NET_HASH = "40024a5bec0fa2cfe1d11029f039886842481fe253c1084cf4a7499563140f4a"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def docker(mounts, work, args, stdout=None, seconds=None):
    cmd = ["docker", "run", "--pull=never", "--rm", "--network", "none"]
    for source, target, writable in mounts:
        cmd.extend(["-v", f"{source}:{target}:{'rw' if writable else 'ro'}"])
    program = ICARUS + args[0] if not args[0].startswith("/") else args[0]
    if seconds is None:
        cmd += ["-w", work, "--entrypoint", program, IMAGE, *args[1:]]
    else:
        cmd += ["-w", work, "--entrypoint", "/usr/bin/timeout", IMAGE, str(seconds), program, *args[1:]]
    subprocess.run(cmd, check=True, stdout=stdout, stderr=subprocess.STDOUT if stdout else None)


def prepare(root, kit):
    manifest = json.loads((root / "experiments/build7/blind/freeze.json").read_text())
    require(manifest["netlist"] == NET_HASH, "unexpected hardware freeze")
    checks = {}
    for name in RTL:
        checks[name] = digest((root / "src" / name).read_bytes())
    loader = root / "experiments/hx711_timing/loader_tasks.vh"
    checks[loader.name] = digest(loader.read_bytes())
    MODEL_DIR.mkdir(exist_ok=True)
    archive = kit.read_bytes()
    require(digest(archive) == manifest["physical_zip"], "physical kit hash")
    with zipfile.ZipFile(io.BytesIO(archive)) as outer:
        raw = outer.read("build7-qualification.zip")
    require(digest(raw) == manifest["qualification_zip"], "qualification archive")
    with zipfile.ZipFile(io.BytesIO(raw)) as inner:
        for name in (*RAM, *CELLS, NET):
            member = ("final/nl/" if name == NET else "models/") + name
            data = inner.read(member)
            checks[name] = digest(data)
            require(checks[name] == manifest["files"][name], name)
            (MODEL_DIR / name).write_bytes(data)
    for name, sha in checks.items():
        require(manifest["files"][name] == sha, f"frozen input differs: {name}")
    mount = [(root, "/chip", False), (HERE, "/harness", False), (MODEL_DIR, "/build", True)]
    binaries = {}
    for model in ("rtl", "gates"):
        sources = [f"/build/{f}" for f in RAM]
        sources += [f"/chip/src/{f}" for f in RTL] if model == "rtl" else [
            f"/build/{f}" for f in (*CELLS, NET)]
        cmd = ["iverilog", "-g2012", "-DFUNCTIONAL", "-s", "pins_tb",
               "-I", "/chip/src", "-I", "/chip/experiments/hx711_timing",
               "-o", f"/build/{model}.vvp", *sources, "/harness/pins_tb.sv"]
        docker(mount, "/build", cmd)
        binaries[model] = digest((MODEL_DIR / f"{model}.vvp").read_bytes())
    image_id = subprocess.check_output(["docker","image","inspect","--format","{{.Id}}",IMAGE],text=True).strip()
    write_json(MODEL_DIR / "build.json", {
        "hardware_files_sha256": checks, "binaries_sha256": binaries,
        "physical_archive": manifest["physical_zip"], "qualification_archive": manifest["qualification_zip"],
        "hosted_commit": manifest["hosted_commit"], "hosted_run": manifest["run_id"],
        "testbench_sha256": digest((HERE/"pins_tb.sv").read_bytes()), "container_image": image_id,
        "review_checkout":subprocess.check_output(["git","-C",str(root),"rev-parse","HEAD"],text=True).strip(),
        "frequency_hz":50000000, "sdf":False,
    })


def parse_events(text):
    events = []
    for line in text.splitlines():
        require(re.fullmatch(r"[0-9]+\s+[0-9a-fA-F]{1,2}\s+[0-9a-fA-F]{1,2}",line), f"bad peer row: {line}")
        cycle, host, drive = line.split()
        event = (int(cycle), int(host,16), int(drive,16))
        require(event[0] > events[-1][0] if events else event[0] == 0, "peer order/first row")
        events.append(event)
    require(len(events) >= 2, "peer length")
    return events


def run(model, image, peer, output):
    compiled = json.loads((MODEL_DIR / "build.json").read_text())
    require(digest((HERE/"pins_tb.sv").read_bytes()) == compiled["testbench_sha256"], "recompile modified fixture")
    require(digest((MODEL_DIR / f"{model}.vvp").read_bytes()) == compiled["binaries_sha256"][model], "compiled binary hash")
    program = image.read_bytes()
    words = program.decode("ascii").splitlines()
    require(1 <= len(words) <= 512 and all(re.fullmatch(r"[0-9A-Fa-f]{1,4}",w) for w in words),"invalid program")
    stimulus = peer.read_bytes()
    events = parse_events(stimulus.decode("ascii"))
    output.mkdir(parents=True, exist_ok=False)
    (output/"image.hex").write_bytes(program)
    (output/"host.txt").write_bytes(stimulus)
    mounts = [(MODEL_DIR,"/build",False),(output,"/run",True)]
    started = time.monotonic()
    try:
        with (output/"simulation.log").open("w") as log:
            docker(mounts,"/run",["vvp",f"/build/{model}.vvp",f"+SIZE={len(words)}"],log,seconds=1800)
    except subprocess.CalledProcessError as exc:
        write_json(output/"receipt.json",{"model":model,"status":"timeout" if exc.returncode==124 else "simulation-error",
            "returncode":exc.returncode,"elapsed_wall_seconds":round(time.monotonic()-started,3),"wall_limit_seconds":1800,
            "image_sha256":digest(program),"peer_sha256":digest(stimulus),
            "compile_receipt_sha256":digest((MODEL_DIR/"build.json").read_bytes())})
        raise
    log = (output/"simulation.log").read_text()
    require(f"verified_words={len(words)} arms=1 engine=0" in log,"missing upload verification")
    require(f"capture_complete cycles={events[-1][0]} " in log,"incomplete capture")
    with (output/"pins.csv").open() as trace:
        rows = csv.reader(trace)
        require(next(rows) == ["cycle","ns","host","drive","pads","oe","out"],"incorrect trace schema")
        seen = []
        last = -1
        count = 0
        for cycle, ns, *fields in rows:
            t = int(ns)
            h,d,p,o,v = (int(f,16) for f in fields)
            require(t >= last and int(cycle)==t//20, "bad timestamp")
            require(p==((h & ~o) | (v & o)) and not ((v ^ h) & d & o) and not (o & 0xf0), "bad pad resolution")
            if not seen or seen[-1][1:] != (h,d):
                require(t%20==0,"peer phase changed")
                seen.append((t//20,h,d))
            last=t
            count+=1
        expected = [e for i,e in enumerate(events) if i==0 or e[1:]!=events[i-1][1:]]
        require(seen==expected and last==events[-1][0]*20,"peer trace mismatch")
    write_json(output/"receipt.json",{"model":model,"status":"capture-complete","elapsed_wall_seconds":round(time.monotonic()-started,3),
        "wall_limit_seconds":1800,"frequency_hz":50000000,"sdf":False,
        "words":len(words),"peer_events":len(events),"end_cycle":events[-1][0],
        "trace_rows":count,"image_sha256":digest(program),"peer_sha256":digest(stimulus),
        "pins_sha256":digest((output/"pins.csv").read_bytes()),
        "compile_receipt_sha256":digest((MODEL_DIR/"build.json").read_bytes())})


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--prepare",action="store_true")
    cli.add_argument("--source",type=Path,default=os.environ.get("BUSCRAFT_SOURCE"))
    cli.add_argument("--physical",type=Path,default=os.environ.get("B7_PHYSICAL"))
    cli.add_argument("--model",choices=("rtl","gates"))
    cli.add_argument("--image",type=Path)
    cli.add_argument("--peer",type=Path)
    cli.add_argument("--out",type=Path)
    args = cli.parse_args()
    if args.prepare:
        if not (args.source and args.physical):
            cli.error("preparation requires --source and --physical (or BUSCRAFT_SOURCE and B7_PHYSICAL)")
        prepare(args.source.resolve(),args.physical.resolve())
    if args.model:
        if not (args.image and args.peer and args.out):
            cli.error("running a model requires --image, --peer and --out")
        run(args.model,args.image,args.peer,args.out.resolve())
    if not (args.model or args.prepare):
        cli.error("select --prepare or --model")


if __name__=="__main__":
    main()
