# SPDX-License-Identifier: Apache-2.0
"""Cold-boot one Linux driver against the live Buscraft pin simulation."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import guest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from replay import compile_model, require

HERE = Path(__file__).resolve().parents[1]


def boot(work, folder, name, arm, model):
    source = HERE / "first" / name
    item = json.loads((source / "entry.json").read_bytes())
    addr = item["addr"]
    folder.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(source / f"{arm}.hex", folder / "target.hex")
    shutil.copyfile(source / "watch.hex", folder / "watch.hex")
    t, w = [len((folder / f).read_bytes().splitlines()) for f in ("target.hex", "watch.hex")]
    cmd = ["vvp", model, f"+SIZE={t}", f"+WATCH={w}", "+H=1320000", "+OFFSET=3000"]
    with (folder / "sim.log").open("w") as err, (folder / "exchanges.jsonl").open("w") as tx:
        sim = subprocess.Popen(cmd, cwd=folder, text=True, stderr=err,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            ready = sim.stdout.readline().strip()
            require(ready == f"READY {t} {w}", f"upload failed: {ready}")
            last = 0

            def exchange(seq, phase, data, n):
                nonlocal last
                strobe = int(phase != last)
                last = phase
                require(0 < len(data) <= 6 and 0 <= n <= 6, "unsupported transfer")
                print(seq, addr, len(data), n, strobe, data.ljust(6, b"\0").hex(" "),
                      file=sim.stdin, flush=True)
                line = sim.stdout.readline()
                tag, index, ns, status, alarm, *values = line.split()
                require(tag == "RESULT" and int(index) == seq, line)
                require(status in ("0", "1") and len(values) == (n if status == "0" else 0), line)
                reply = bytes.fromhex("".join(values)) if status == "0" else None
                row = dict(seq=seq, phase=phase, alarm=int(alarm), tx=data.hex(), n=n,
                           ns=int(ns), rx=reply.hex() if reply is not None else None)
                print(json.dumps(row), file=tx, flush=True)
                return reply

            log = guest.interactive(work, folder, item["driver"], addr, 7, 121, exchange, name)
            print(*([0] * 11), file=sim.stdin, flush=True)
            vote = sim.stdout.readline().strip()
            require(vote.startswith("VOTE ") and sim.wait(timeout=10) == 0, "simulator shutdown")
            (folder / "vote.txt").write_text(vote + "\n")
            print(*(line for line in log.splitlines() if line.startswith("MATRIX_")), sep="\n")
        finally:
            if sim.poll() is None:
                sim.kill()
            sim.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="output directory from build.sh")
    parser.add_argument("name", choices=json.loads((HERE / "draw.json").read_bytes())["selected"])
    parser.add_argument("arm", choices=("clean", "challenge"))
    parser.add_argument("out", type=Path, help="new directory for this boot")
    parser.add_argument("--gates", type=Path, help="Buscraft-physical.zip or flat model directory")
    args = parser.parse_args()
    for f in ("kernel/Image", "guest.cpio.gz"):
        if not (args.work / f).is_file():
            parser.error(f"missing {args.work / f}")
    with TemporaryDirectory() as temp:
        boot(args.work, args.out, args.name, args.arm, compile_model(Path(temp), args.gates))
