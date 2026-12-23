# SPDX-License-Identifier: Apache-2.0
"""Run the streaming Ethernet firmware on Build 7 RTL and optional functional gates."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from verify_stream import HERE, inspect, schedule, select_cases
from replay import REV, frozen_rig  # ../ethernet-burst, on the path from verify_stream


def simulate(build, folder, case, words):
    folder.mkdir(parents=True)
    for i in range(4):
        shutil.copyfile(build / f"{i}.hex", folder / f"{i}.hex")
    _, edges = schedule(case)
    (folder / "edges.txt").write_text("".join(f"{t} {v}\n" for t, v in edges))
    print("started", build.name, case, flush=True)
    with (folder / "log").open("w") as log:
        subprocess.run(
            ["vvp", build / "model.vvp"],
            cwd=folder,
            check=True,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=3600,
        )
    lines = (folder / "log").read_text().splitlines()
    assert f"PASS active=4 words={words}" in lines, (folder, lines[-5:])
    assert not any(
        w in line.lower()
        for line in lines
        for w in ("error", "fatal", "warning", "unable")
    ), folder
    result = inspect(case, (folder / "pins.csv").read_bytes())
    print(build.name, case, "passed", result["frames"], "frames", flush=True)
    return result


def record(work, report):
    with ZipFile(work / "captures.zip", "x") as z:
        for name in report["cases"]:
            raw = (work / "rtl" / name / "pins.csv").read_bytes()
            z.writestr(
                ZipInfo(name + ".csv"), raw, compress_type=ZIP_DEFLATED, compresslevel=9
            )
    (work / "results.json").write_text(json.dumps(report, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--physical", type=Path, required=True, help="Buscraft-physical.zip"
    )
    parser.add_argument("--out", type=Path, required=True, help="new scratch directory")
    parser.add_argument(
        "--gates", action="store_true", help="also check functional gates"
    )
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--case", action="append", help="one schedule, repeatable")
    parser.add_argument("--long", action="store_true", help="add random256")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--record", action="store_true", help="save results and captures in --out"
    )
    mode.add_argument(
        "--reference", type=Path, default=HERE, help="directory with results.json"
    )
    args = parser.parse_args()
    cases = select_cases(args.case, args.long)
    expected = (
        None
        if args.record
        else json.loads((args.reference / "results.json").read_text())
    )
    if expected and not set(cases) <= expected["cases"].keys():
        parser.error(
            "requested case absent from reference, use --record or a different --reference"
        )
    work = args.out.resolve()
    work.mkdir(parents=True)
    os.environ["TMPDIR"] = str(work)
    os.environ["B7_PHYSICAL"] = str(args.physical.resolve())
    run = frozen_rig(work)
    import firmware

    run.receiver.ROUTES = firmware.ROUTES
    images = firmware.images()
    sizes = list(map(len, images))
    assert len(images) == len(firmware.ROUTES) == 4 and all(
        1 <= s <= 512 for s in sizes
    )
    print("program words", sizes, flush=True)
    models = ["gates", "rtl"] if args.gates else ["rtl"]
    builds = {m: work / "models" / m for m in models}
    report = dict(
        rig_commit=REV,
        firmware_sha256=sha256((HERE / "firmware.py").read_bytes()).hexdigest(),
        words=sizes,
        programs_sha256=[sha256(run.image(p).encode()).hexdigest() for p in images],
    )
    if expected is not None:
        for key, value in report.items():
            assert value == expected[key], key
    report["simulator"] = subprocess.check_output(
        ["vvp", "-V"], stderr=subprocess.STDOUT, text=True
    ).splitlines()[0]
    report["cases"] = {}
    report["gates_sha256"] = {}
    with ThreadPoolExecutor(args.jobs) as pool:
        jobs = {}
        for model, build in builds.items():
            run.compile_model(build, model, images)
            for i, digest in enumerate(report["programs_sha256"]):
                assert sha256((build / f"{i}.hex").read_bytes()).hexdigest() == digest
            for case in cases:
                jobs[model, case] = pool.submit(
                    simulate, build, work / model / case, case, sum(sizes)
                )
        for case in cases:
            result = jobs["rtl", case].result()
            if expected is not None:
                assert result == expected["cases"][case], ("reference mismatch", case)
            report["cases"][case] = result
            if args.gates:
                gates = jobs["gates", case].result()
                assert gates == result, ("model mismatch", case)
                digest = gates["pins_sha256"]
                if expected is not None and expected["gates_sha256"]:
                    assert digest == expected["gates_sha256"][case], case
                report["gates_sha256"][case] = digest
    if args.record:
        record(work, report)
        print("recorded", work)
    else:
        print("matched", args.reference)


if __name__ == "__main__":
    main()
