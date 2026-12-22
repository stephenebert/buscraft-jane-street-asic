#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Optional Icarus replay. Compare every driven transition to a stored run."""

import argparse
import importlib.util
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

from verify import CAPTURES, HERE, MAPPINGS, SLOW, records, require, s, stimulus


def builder():
    """Use the common model checks and wire guard with this experiment's testbench."""
    path = HERE.parent / "four-readers/run.py"
    spec = importlib.util.spec_from_file_location("reader_build", path)
    reader = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = reader
    spec.loader.exec_module(reader)
    reader.HERE = HERE / "protocol"
    return reader


def compare(folder, plan, z):
    view, mapping = folder.name.split("-")
    timed = view == "slow"
    lines = (folder / "run.log").read_text().splitlines()
    warnings = [line for line in lines if "WARNING:" in line]
    require(
        len(warnings) == (3044 if timed else 0)
        and all(
            line.startswith("SDF WARNING:") and line.endswith("TIMINGCHECK not supported.")
            for line in warnings
        ),
        "unexpected simulator diagnostics",
    )
    last = int((folder / "input.txt").read_bytes().splitlines()[-1].split()[0]) + 1000000
    require(
        any(
            line.startswith(f"readbacks 1604, B engine {mapping[1]}, core falling edge ")
            for line in lines
        ),
        "initial load",
    )
    require(
        lines[-3:-1] == [f"end_ps {last}", "PASS loader, ownership, final status 4/4"]
        and "$finish called" in lines[-1],
        "incomplete run",
    )
    mode = "wire" if timed else "original"
    expected = folder / "expected"
    expected.mkdir()
    (expected / "edges.txt").write_bytes(z.read(f"{mode}/{folder.name}/edges.txt"))
    require(s.active(folder, plan, last) == s.active(expected, plan, last), "pin history changed")
    print(folder.name, "matches every driven transition", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    parser.add_argument("--mapping", choices=MAPPINGS, default="1023")
    parser.add_argument("--view", choices=["rtl", "gates", "slow"], default="rtl")
    parser.add_argument("--physical", type=Path, help="Build 7 Buscraft-physical.zip for gate runs")
    parser.add_argument("--compile-only", action="store_true")
    args = parser.parse_args()
    if args.view != "rtl" and not args.physical:
        parser.error("--physical is required for gates or slow")
    _, stamp, _ = records()
    files, plan = stimulus(stamp)
    work = args.out.resolve()
    work.mkdir(parents=True, exist_ok=False)
    reader = builder()
    reader.build(work, args.physical)
    if args.compile_only:
        return
    folder = work / f"{args.view}-{args.mapping}"
    folder.mkdir()
    for name, data in files.items():
        (folder / name).write_bytes(data)
    timed = args.view == "slow"
    model = "timed" if timed else args.view
    cmd = ["vvp", work / f"{model}.vvp", f"+BENGINE={args.mapping[1]}"]
    if timed:
        cmd.append(f"+SDF={work / SLOW}")
    with (folder / "run.log").open("w") as out:
        reader.wire_delay.run_verified(cmd, cwd=folder, stdout=out, stderr=subprocess.STDOUT, check=True)
    with ZipFile(CAPTURES) as z:
        compare(folder, plan, z)


if __name__ == "__main__":
    main()
