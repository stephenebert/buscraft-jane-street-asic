# SPDX-License-Identifier: Apache-2.0
"""Run or regrade the same 24 complete profiles. One receipt, no resampling."""

import argparse
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from draw import verify
from forecast import HERE, ENGINES, CORNERS, check, digest
from score import bind, score

ORDER = [
    "dali",
    "t55xx",
    "microwire",
    "swd",
    "onewire_link",
    "dcf77",
    "ir_rc6",
    "am230x",
]


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def simulate(args, role, corner, choice, image, folder):
    out = args.work / role / corner
    cmd = [
        sys.executable,
        "-B",
        str(HERE / "fixture/timed.py"),
        "run",
        "--source",
        args.repo,
        "--compiled",
        args.compiled,
        "--corner",
        corner,
        "--engine",
        str(choice["engine"]),
        "--delay-ps",
        str(choice["delay_ps"]),
        "--image",
        image,
        "--peer",
        folder / "host.txt",
        "--out",
        out,
    ]
    print(datetime.now().isoformat(), "start", role, corner, flush=True)
    subprocess.run(cmd, check=True)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--archive", type=Path, required=True)
    ap.add_argument("--repo", type=Path, default=HERE.parents[1])
    ap.add_argument("--receipt", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument(
        "--compiled", type=Path, help="without this, regrade the saved records only"
    )
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    receipt = json.loads(a.receipt.read_text())
    check(verify(receipt["event"], receipt["mirrors"], a.repo) == receipt, "draw")
    for key, expected in json.loads((HERE / "register.json").read_text()).items():
        check(digest(HERE / key) == expected, "changed registration input " + key)
    a.out.mkdir(parents=True, exist_ok=True)
    picks = receipt["selection"]
    todo = {}
    if a.compiled:
        check(
            json.loads((a.compiled / "build.json").read_text())["views"]
            == json.loads((HERE / "build.json").read_text())["views"],
            "SDF identity",
        )
        for r in ORDER:
            d = a.work / r
            d.mkdir(parents=True, exist_ok=True)
            image, *_ = bind(a.archive, r, picks[r], d)
            for c in CORNERS:
                if not (d / c).exists():
                    todo[r, c] = [a, r, c, picks[r], image, d]
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        tasks = {pool.submit(simulate, *job): key for key, job in todo.items()}
        for f in as_completed(tasks):
            r, c = tasks[f]
            if f.exception():
                print("incomplete", r, c, str(f.exception()), flush=True)
    results = []
    for r in ORDER:
        for c in CORNERS:
            path = a.work / r / c
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    result = score(a.archive, r, c, picks[r], path, Path(tmp))
            except Exception as exc:
                result = dict(role=r, corner=c, passed=False, incomplete=str(exc))
            results.append(result)
            print(r, c, result["passed"], result.get("incomplete", ""))
    save(a.out / "scores.json", results)
    check(
        all(row["passed"] for row in results) and len(results) == 3 * len(ENGINES),
        "see scores.json",
    )


if __name__ == "__main__":
    main()
