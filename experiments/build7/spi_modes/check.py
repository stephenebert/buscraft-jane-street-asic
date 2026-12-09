# SPDX-License-Identifier: Apache-2.0
"""Verify exact bit transitions and loader readbacks, including negative cases."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from ..blind import run as rig
from ..census.external import inventory, runner
from ..controller_decode import read as old_capture
from ..spi_uart.firmware import aligned_spi
from .decode import controls, decode, read, require
from .firmware import TX, image, program
from .run import CASES, OFFSETS, fixture

ROOT = rig.ROOT / "results/build7"
RESULTS = ROOT / "spi_modes"
NORMAL = "5C E2 81 36"
EXPECTED = {"changed": "A3 1D 7E C9", "missed": "AE 71 40 9B"}
MODELS = ("rtl", "gates")


def history(rows):
    """Per-wire event lists preserve pulses even if they occupy zero simulated time."""
    return [
        [
            (r.ps, (r[field] >> bit) & 1)
            for i, r in enumerate(rows)
            if not i or (rows[i - 1][field] ^ r[field]) & (1 << bit)
        ]
        for field in range(1, 5)
        for bit in range(8)
    ]


def compare_pair(rtl, gates, case, mode):
    captures = [read(path) for path in (rtl, gates)]
    # Each raw recording has to decode before comparing simultaneous launches.
    a, b = (decode(path, mode) for path in (rtl, gates))
    require(a == b, "decoded metrics differ")
    require(history(captures[0]) == history(captures[1]), "per-bit transitions differ")
    identical = rtl.read_bytes() == gates.read_bytes()
    if not identical:
        require(mode in (1, 3) and case in ("base", "changed", "pulse"), "unexpected raw mismatch")
        require({r.ps: r for r in captures[0]} == {r.ps: r for r in captures[1]}, "settled pins")
    return a, identical, [len(rows) for rows in captures]


def expected_log(case):
    rx = EXPECTED.get(case, NORMAL).replace(" ", "").lower()
    return [
        line
        for mode in range(4)
        for line in (
            f"mode={mode} verified={len(program(mode))} profile=0701",
            f"mode={mode} rx={rx} halt=1 released=1",
        )
    ]


def files():
    for model in MODELS:
        for case in CASES:
            for name in ("loader.txt", "0.csv", "1.csv", "2.csv", "3.csv"):
                yield Path(model, case, name)
    for mode in range(4):
        yield Path(f"{mode}.hex")


def pack(work, target):
    """Keep both raw CSVs even when only the simulator delta order differs."""
    for model in MODELS:
        for delay in (19, 20, 21):
            build = work / model / f"launch{delay}"
            require((build / "pins_tb.sv").read_text() == fixture(delay), "test fixture")
            sources = rig.RAM if model == "rtl" else (*rig.RAM, *rig.CELLS, rig.NET)
            for name in sources:
                require(rig.digest((build / name).read_bytes()) == rig.FREEZE["files"][name], name)
        for case in CASES:
            for mode in range(4):
                require(
                    (work / model / case / f"{mode}.hex").read_text() == image(mode), "load file"
                )
    with ZipFile(target, "x") as z:
        for relative in files():
            if relative.name == "loader.txt":
                lines = (work / relative.parent / "simulation.log").read_text().splitlines()
                require(len(lines) == 9 and "$finish called at" in lines[-1], "simulator log")
                data = ("\n".join(lines[:-1]) + "\n").encode()
            elif relative.suffix == ".hex":
                data = (work / "rtl/base" / relative).read_bytes()
            else:
                data = (work / relative).read_bytes()
            z.writestr(ZipInfo(relative.as_posix()), data, compress_type=ZIP_DEFLATED)


def samples(path):
    """The functional gates switch on a 1 ns grid. Decoding above checks all raw rows."""
    rows = read(path)
    require(all(r.ps % 1000 == 0 for r in rows), "sigrok sampling resolution")
    return [(r.ps // 1000, *r[1:]) for r in {r.ps: r for r in rows}.values()]


def sigrok(rows, mode):
    pins = dict(clk=2, cs=3, mosi=0, miso=1)
    options = dict(cpol=mode >> 1, cpha=mode & 1)
    result = {}
    for line in ("mosi", "miso"):
        notes = runner.decode(rows, "spi", pins, options, step_ns=1, annotations=line + "-data")
        result[line] = " ".join(n["text"] for n in notes)
    return result


def check_trial(folder, mode, case, saved):
    paths = [folder / m / case / f"{mode}.csv" for m in MODELS]
    obs, identical, counts = compare_pair(*paths, case, mode)
    tx = "03 AC 70 4D"
    rx = EXPECTED.get(case, NORMAL)
    require(obs["mosi"] == tx and obs["miso"] == rx, "unexpected data at sample edge")
    require(obs["active_half_ps"] == obs["idle_half_ps"] == [200000, 200000], "half period")
    require(obs["period_counts_ps"] == {"400000": 28}, "within-byte clock")
    phase = mode & 1
    require(obs["cs_to_first_edge_ps"] == (200000 if phase else 180000), "select setup")
    require(obs["last_edge_to_cs_ps"] == 220000, "select hold")
    require(obs["interbyte_idle_ps"] == [320000 if phase else 280000, 280000, 280000], "gap")
    outside = obs["miso_outside_launch_ps"]
    require(obs["undriven_samples"] == ([0] if case == "missed" else []), "peer drive")
    if case == "missed":
        require(len(outside) == 17 and all(t == 40000 for _, t in outside), "late data")
        require(obs["miso_plus_140ns"] == NORMAL, "missing shifted negative control")
    else:
        expected = [[0, 60000], [0, 180000]] if case == "pulse" else []
        require(outside == expected, "unexpected transitions")
        require(obs["miso_plus_140ns"] == ("DC E2 81 36" if case == "pulse" else rx), "late decode")
        setup = (200 if phase else 180) - OFFSETS.get(case, 20)
        require(obs["miso_setup_ps"] == setup * 1000, "target launch timing")
    rows = samples(paths[1])
    if mode == 0 and case in ("base", "changed", "pulse"):
        old_name = "late" if case == "pulse" else case
        require(
            rows == old_capture(ROOT / "spi_uart" / f"burst-{old_name}" / "pins.csv"),
            "mode 0 regression",
        )
    external = sigrok(rows, mode) if saved is None else saved["sigrok"]
    require(external == {"mosi": tx, "miso": rx}, "sigrok decode")
    return dict(
        pins=obs,
        raw_csv_identical=identical,
        row_counts=dict(zip(MODELS, counts)),
        sha256={m: rig.digest(p.read_bytes()) for m, p in zip(MODELS, paths)},
        controls={m: controls(p, mode) for m, p in zip(MODELS, paths)},
        sigrok=external,
    )


def grade(archive, saved=None):
    rig.check_inputs()
    require(program(0) == aligned_spi(TX, 10), "different mode 0 control image")
    decoder = runner.inventory()["spi"]
    if saved is None:
        require(inventory.collect()["spi"] == decoder, "sigrok decoder identity")
    cases = {}
    with TemporaryDirectory() as tmp, ZipFile(archive) as z:
        folder = Path(tmp)
        require(sorted(z.namelist()) == sorted(p.as_posix() for p in files()), "record inventory")
        for name in files():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(z.read(name.as_posix()))
        for i in range(4):
            require((folder / f"{i}.hex").read_text() == image(i), "assembled image")
        for case in CASES:
            for model in MODELS:
                log = (folder / model / case / "loader.txt").read_text().splitlines()
                require(log == expected_log(case), f"{case}/{model}: program or SRAM readback")
            for mode in range(4):
                key = f"mode{mode}-{case}"
                cases[key] = check_trial(
                    folder, mode, case, None if saved is None else saved["cases"][key]
                )
    return dict(
        clock_hz=50_000_000,
        sdf=False,
        target_launch_controls_ns=OFFSETS,
        hosted_netlist_sha256=rig.FREEZE["netlist"],
        decoder_sha256=decoder["sha256"],
        fixture_sha256={str(n): rig.digest(fixture(n).encode()) for n in (19, 20, 21)},
        captures_sha256=rig.digest(archive.read_bytes()),
        firmware={
            str(i): dict(words=len(program(i)), sha256=rig.digest(image(i).encode()))
            for i in range(4)
        },
        cases=cases,
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--collect", type=Path, help="package a fresh simulation run")
    cli.add_argument("--results", type=Path, default=RESULTS)
    cli.add_argument("--decode", action="store_true", help="run the pinned sigrok image locally")
    args = cli.parse_args()
    archive = args.results / "captures.zip"
    record = args.results / "result.json"
    if args.collect:
        if not args.decode or args.results.exists():
            cli.error("--collect requires --decode and a fresh results directory")
        with TemporaryDirectory() as tmp:
            fresh = Path(tmp) / archive.name
            pack(args.collect, fresh)
            result = grade(fresh)
            args.results.mkdir(parents=True)
            archive.write_bytes(fresh.read_bytes())
            rig.save(record, result)
    else:
        saved = json.loads(record.read_text())
        result = grade(archive, None if args.decode else saved)
        require(result == saved, "record changed")
    trials = list(result["cases"].values())
    print(len(trials), "RTL/gate pairs with identical signal histories and reported bytes")
    print(sum(r["raw_csv_identical"] for r in trials), "byte-identical raw CSV pairs")
    print(sum(len(v) for r in trials for v in r["controls"].values()), "altered records detected")
    print("PASS fresh sigrok decode" if args.decode else "SKIP fresh sigrok decode (use --decode)")


if __name__ == "__main__":
    main()
