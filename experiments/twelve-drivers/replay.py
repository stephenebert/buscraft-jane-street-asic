# SPDX-License-Identifier: Apache-2.0
"""Replay the recorded controller requests at the pins without booting Linux."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from experiments.build7.blind.run import (
    CELLS, FREEZE, LOADER, NET, RAM, RTL, digest, extract_models, require,
)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def compile_model(out, gates=None):
    """Compile the pin bench and frozen hardware in a scratch directory."""
    out = out.resolve()
    if gates is None:
        files = [ROOT / "test/models/ihp" / name for name in RAM]
        files.extend(ROOT / "src" / name for name in RTL)
    else:
        models = gates.resolve()
        if models.is_file():
            extract_models(models, out, gates=True)
            models = out
        files = [models / name for name in (*RAM, *CELLS, NET)]
    for path in [*files, LOADER]:
        require(digest(path.read_bytes()) == FREEZE["files"][path.name], path.name)
    subprocess.run(
        ["iverilog", "-g2012", "-DFUNCTIONAL", "-s", "pins_tb", "-I", LOADER.parent,
         "-I", ROOT / "src", "-o", "pins.vvp", *files, HERE / "bench.sv"],
        cwd=out, check=True,
    )
    return out / "pins.vvp"


def _requests(address, calls):
    # As in the live bridge, a change of sample pulses UIO2. The bench gets
    # neither the sample number nor any expected reply, alarm or timestamp.
    lines = []
    last = 0
    for seq, call in enumerate(calls, 1):
        data = bytes.fromhex(call["tx"])
        n = call["n"]
        require(call["seq"] == seq and 0 < len(data) <= 6 and 0 <= n <= 6, f"request {seq}")
        strobe = int(call["phase"] != last)
        last = call["phase"]
        payload = data.ljust(6, b"\0").hex(" ")
        lines.append(f"{seq} {address} {len(data)} {n} {strobe} {payload}")
    lines.append("0 0 0 0 0 0 0 0 0 0 0")
    return "\n".join(lines) + "\n"


def _run(root, out, archive, name, model, arm):
    case = f"cases/{name}/{model}-{arm}"
    folder = out / name / arm
    folder.mkdir(parents=True)
    first = root / "first" / name
    address = json.loads((first / "entry.json").read_bytes())["addr"]
    shutil.copyfile(first / f"{arm}.hex", folder / "target.hex")
    shutil.copyfile(first / "watch.hex", folder / "watch.hex")
    size, watch = (len((folder / f).read_bytes().splitlines()) for f in ("target.hex", "watch.hex"))
    calls = [json.loads(s) for s in archive.read(f"{case}/exchanges.jsonl").splitlines()]
    result = subprocess.run(
        ["vvp", out / "pins.vvp", f"+SIZE={size}", f"+WATCH={watch}", "+H=1320000", "+OFFSET=3000"],
        cwd=folder, input=_requests(address, calls), text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    require(result.returncode == 0, f"{case}: {result.stdout[-500:]}")
    lines = result.stdout.splitlines()
    require(len(lines) >= len(calls) + 2 and lines[0] == f"READY {size} {watch}", f"{case}: upload")
    for seq, call in enumerate(calls, 1):
        reply = call["rx"]
        expected = ["RESULT", str(seq), str(call["ns"]), str(int(reply is None)), str(call["alarm"])]
        expected.extend(bytes.fromhex(reply or "").hex(" ").split())
        require(lines[seq].split() == expected, f"{case}: exchange {seq}: {lines[seq]}")

    pins = (folder / "pins.csv").read_bytes()
    if name == "ltc2991":
        # The guest exited after four setup writes. The replay's normal
        # shutdown adds one idle sample and a vote absent from the recording.
        require(len(calls) == 4 and all(c["phase"] == c["n"] == 0 for c in calls), f"{case}: setup")
        pins, final, _ = pins.rsplit(b"\n", 2)
        require(final.endswith(b",03,06,03,20") and int(final.split(b",")[0]) > calls[-1]["ns"],
                f"{case}: shutdown")
        pins += b"\n"
    else:
        require(lines[len(calls) + 1] == archive.read(f"{case}/vote.txt").decode().strip(), f"{case}: vote")
    require(pins == archive.read(f"{case}/pins.csv"), f"{case}: pin trace")
    return len(calls)


def replay(root, jobs, gates=None):
    model = "rtl" if gates is None else "gates"
    names = json.loads((root / "draw.json").read_bytes())["selected"]
    require(len(names) == len(set(names)) == 12 and all(n.isalnum() for n in names), "draw")
    with TemporaryDirectory() as tmp, ZipFile(root / "recordings.zip") as archive:
        out = Path(tmp)
        compile_model(out, gates)
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            runs = [pool.submit(_run, root, out, archive, name, model, arm)
                    for name in names for arm in ("clean", "challenge")]
            total = sum(run.result() for run in runs)
    require(total == 742, "transfer count")
    print(f"{model}: {len(runs)} cases, {total} transfers. All recorded replies, alarms and pin traces match.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=4, help="parallel simulator processes (default 4)")
    parser.add_argument("--gates", type=Path, metavar="PATH",
                        help="use functional gates from Buscraft-physical.zip or a flat model directory")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    replay(HERE, args.jobs, args.gates)
