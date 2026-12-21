# SPDX-License-Identifier: Apache-2.0
"""Replay ten verified controller request streams through fresh RTL instances."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from experiments.build7.blind.run import FREEZE, LOADER, RAM, RTL, digest, require


def _compile(out):
    files = [ROOT / "test/models/ihp" / name for name in RAM]
    files.extend(ROOT / "src" / name for name in RTL)
    for path in [*files, LOADER]:
        require(digest(path.read_bytes()) == FREEZE["files"][path.name], path.name)
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-DFUNCTIONAL",
            "-s",
            "pins_tb",
            "-I",
            LOADER.parent,
            "-I",
            ROOT / "src",
            "-o",
            out / "rtl.vvp",
            *files,
            HERE / "bench.sv",
        ],
        cwd=out,
        check=True,
    )


def _cases(root):
    for name in ("study", "followup"):
        # Compare each observer on the two drivers whose patches change the bus.
        wanted = {(d, b, False) for d in ("ds1621", "lm77") for b in ("stock", "pair")}
        if name == "study":
            wanted.update({("ad7414", "stock", False), ("ds1621", "stock", True)})
        for row in json.loads((root / name / "key.json").read_text()):
            if row["model"] != "rtl" or row["errno"] != 121:
                continue
            key = row["driver"], row["build"], row["clean"]
            if key in wanted:
                wanted.remove(key)
                yield root / name / "cases" / row["id"] / "pins", row
        require(not wanted, f"{name}: missing RTL cases {wanted}")


def _run(out, pins, row):
    folder = out / row["id"]
    folder.mkdir()
    for image in ("target.hex", "watch.hex"):
        shutil.copyfile(pins / image, folder / image)
    size, watch = (len((folder / name).read_bytes().splitlines()) for name in ("target.hex", "watch.hex"))
    calls = [json.loads(s) for s in (pins / "exchanges.jsonl").read_text().splitlines()]

    # All three devices use address 0x48. Only the controller's request goes to
    # the bench. Neither Linux's sample number nor any recorded reply goes in.
    requests = []
    for seq, call in enumerate(calls, 1):
        data = bytes.fromhex(call["tx"])
        require(call["seq"] == seq and 0 < len(data) <= 6 and 0 <= call["n"] <= 6, "request")
        payload = data.ljust(6, b"\0").hex(" ")
        requests.append(f"{seq} {0x48} {len(data)} {call['n']} {payload}")
    requests.append("0 0 0 0 0 0 0 0 0 0")
    result = subprocess.run(
        [
            "vvp",
            out / "rtl.vvp",
            f"+SIZE={size}",
            f"+WATCH={watch}",
            f"+H={row['h']}",
            f"+OFFSET={row['offset']}",
        ],
        cwd=folder,
        input="\n".join(requests) + "\n",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    case = row["id"]
    require(result.returncode == 0, f"{case}: {result.stdout[-500:]}")
    lines = result.stdout.splitlines()
    require(len(lines) >= len(calls) + 2 and lines[0] == f"READY {size} {watch}", f"{case}: upload")
    for seq, call in enumerate(calls, 1):
        reply = call["rx"]
        expected = ["RESULT", str(seq), str(call["ns"]), str(int(reply is None))]
        expected.extend(bytes.fromhex(reply or "").hex(" ").split())
        require(lines[seq].split() == expected, f"{case}: exchange {seq}: {lines[seq]}")
    require(lines[len(calls) + 1] == (pins / "vote.txt").read_text().strip(), f"{case}: vote")
    require((folder / "pins.csv").read_bytes() == (pins / "pins.csv").read_bytes(), f"{case}: pins")
    return len(calls)


def replay(root: Path, jobs: int):
    """Reproduce the RTL recordings from controller requests, without booting Linux."""
    cases = list(_cases(root))
    with TemporaryDirectory() as tmp:
        out = Path(tmp)
        _compile(out)
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            runs = [pool.submit(_run, out, pins, row) for pins, row in cases]
            total = sum(run.result() for run in runs)
    print(f"RTL replay: {len(cases)} cases, {total} exchanges, all replies, votes and pin traces match.")
