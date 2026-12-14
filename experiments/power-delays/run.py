# SPDX-License-Identifier: Apache-2.0
"""Reproduce the 640-clock Build 7 SPI power sample with and without propagation."""

import argparse
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from zipfile import ZipFile

from ..build6.bench import views
from ..build7.blind import run as base
from ..build7.blind.run import digest, require
from ..build7.power import activity, collect
from ..build7.spi_modes import decode
from ..build7.spi_uart import run as spi
from . import waveform, full, reports

RESULTS = base.ROOT / "results/build7"
POWER = json.loads((RESULTS / "power/record.json").read_text())
REFERENCE = POWER["windows"]["burst-base"]
SERIAL = json.loads((RESULTS / "spi_uart/result.json").read_text())
CORNER = "nom_typ_1p20V_25C"
MANIFEST = RESULTS / "census/delay-inputs.json"
DELAY = json.loads(MANIFEST.read_text())
SDF = CORNER + ".sdf"


def sha(path):
    return digest(path.read_bytes())


def alias_list(net):
    names = re.findall(
        r"^\s*(?:sg13cmos5l_tielo|sg13cmos5l_tiehi|" + views.MACRO + r")\s+\\([^\s]+)\s*\(",
        net,
        re.M,
    )
    names.sort(key=lambda n: (-len(n), n))
    return names


def prepare(root):
    """Use the pinned physical kit, reconstructing only the requested SDF corner."""
    root.mkdir(parents=True)
    kit = Path(os.environ["B7_PHYSICAL"])
    require(sha(kit) == base.FREEZE["physical_zip"], "physical kit")
    base.extract_models(kit, root, True)
    with ZipFile(kit) as z, ZipFile(BytesIO(z.read("build7-qualification.zip"))) as build:
        for name in POWER["timing"]:
            [entry] = [n for n in build.namelist() if n.endswith("/" + name)]
            (root / name).write_bytes(build.read(entry))
        [entry] = [
            n
            for n in build.namelist()
            if n.startswith("final/sdf/" + CORNER + "/") and n.endswith(".sdf")
        ]
        raw = build.read(entry).decode()
    # Match the registered SDF date on the scratch copy, as in build7.census.views.
    raw = re.sub(r'(?m)^ \(DATE "[^"]+"\)$', ' (DATE "Sun Dec  6 11:48:49 2026")', raw)
    require(digest(raw.encode()) == DELAY["views"][CORNER]["original"], "original SDF")
    net = (root / base.NET).read_text()
    names = alias_list(net)
    (root / "gates.v").write_text(views.scalar_netlist(views.alias(net, names, False)))
    (root / "sram.v").write_text(views.scalar_model((root / base.RAM[1]).read_text()))
    adapted, checks = views.propagation_only_macro_checks(
        views.sdf_outputs(views.alias(raw, names, True))
    )
    require(checks == DELAY["views"][CORNER]["omitted_macro_checks"], "macro checks")
    (root / SDF).write_text(adapted)


def inputs(root):
    """Pin the emitted program itself, since the assembler has evolved since Build 7."""
    require(
        sha(MANIFEST)
        == json.loads((RESULTS / "hx711-sdf.json").read_text())["input_manifest_sha256"],
        "SDF manifest",
    )
    for name, expected in {
        **DELAY["inputs"],
        **POWER["timing"],
        SDF: DELAY["views"][CORNER]["adapted"],
    }.items():
        require(sha(root / name) == expected, name)
    require(sha(base.LOADER) == base.FREEZE["files"][base.LOADER.name], "loader")
    fixture = spi.HERE / "pins_tb.sv"
    require(sha(fixture) == SERIAL["source_sha256"][fixture.name], "SPI fixture")
    [program] = spi.programs("burst")
    require(
        [dict(words=len(program.splitlines()), sha256=digest(program.encode()))]
        == SERIAL["programs"]["burst"],
        "firmware",
    )
    return program


def fixture(timed, replay=None):
    tb = (spi.HERE / "pins_tb.sv").read_text()
    mark = "        origin=$time; capture=1; sample();"
    require(tb.count(mark) == 1, "capture hook")
    tb = tb.replace(mark, mark + '\n        $dumpfile("raw.vcd"); $dumpvars(0,dut);')
    if timed:
        tb = (
            tb.replace(
                "    reg clk",
                """    string sdf_path;
    initial begin
        if (!$value$plusargs("SDF=%s",sdf_path)) $fatal(1,"missing SDF");
        $sdf_annotate(sdf_path,dut);
    end
    reg clk""",
            )
            .replace("($time-origin)/1000,host", "($time-origin),host")
            .replace('"ns,host', '"ps,host')
        )
    if replay is not None:
        # Drive the exact delayed peer events into the functional model. In
        # the original fixture zero-delay SCK makes MISO race a core rise.
        lines = ["    task spi_peer;", "        begin"]
        last = 0
        for a, b in zip(replay, replay[1:]):
            if (a.host, a.drive) != (b.host, b.drive):
                lines.append(
                    f"            #{b.ps - last}; drive=8'h{b.drive:02x}; host=8'h{b.host:02x};"
                )
                last = b.ps
        lines.extend(["        end", "    endtask"])
        tb = re.sub("    task spi_peer;.*?    endtask", "\n".join(lines), tb, flags=re.S)
    return tb


def simulate(root, name, program, replay=None):
    folder = root / name
    folder.mkdir()
    timed = name == "timed"
    (folder / "window.sv").write_text(fixture(timed, replay))
    (folder / "0.hex").write_text(program)
    files = [root / f for f in (*base.RAM, *base.CELLS, base.NET)]
    flags = ["-DFUNCTIONAL"]
    if name in ("adapted", "timed"):
        files[1], files[-1] = root / "sram.v", root / "gates.v"
    if timed:
        flags = ["-gspecify", "-ginterconnect", "-Tmax"]
    print(name, "compile and run", flush=True)
    with (folder / "compile.log").open("w") as f:
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                *flags,
                "-s",
                "pins_tb",
                "-I",
                base.LOADER.parent,
                "-I",
                base.ROOT / "src",
                "-o",
                "pins.vvp",
                *files,
                "window.sv",
            ],
            cwd=folder,
            check=True,
            stdout=f,
            stderr=subprocess.STDOUT,
        )
    with (folder / "run.log").open("w") as f:
        subprocess.run(
            [
                "vvp",
                "pins.vvp",
                f"+SIZE0={len(program.splitlines())}",
                "+SIZE1=0",
                "+COUNT=4",
                "+PEER=5ce28136",
                "+BAD=0",
                *([f"+SDF={root / SDF}"] if timed else []),
            ],
            cwd=folder,
            check=True,
            stdout=f,
            stderr=subprocess.STDOUT,
        )


def peer_rows(root):
    rows = decode.read(root / "timed/pins.csv")
    return [
        r._replace(ps=r.ps - (0 if i == 0 else 2 if i == len(rows) - 1 else 1))
        for i, r in enumerate(rows)
    ]


def validate(root):
    program = inputs(root)
    reference = RESULTS / "spi_uart/burst-base"
    expected = (reference / "gates.txt").read_text().splitlines()[:-1]
    for case in ("functional", "adapted", "timed", "matched"):
        folder = root / case
        require(
            (folder / "window.sv").read_text()
            == fixture(case == "timed", peer_rows(root) if case == "matched" else None)
            and (folder / "0.hex").read_text() == program,
            case,
        )
        warnings = (folder / "compile.log").read_text().splitlines()
        require(
            all("warning: Timing checks are not supported." in w for w in warnings),
            "compile warning",
        )
        lines = (folder / "run.log").read_text().splitlines()
        skipped = DELAY["views"][CORNER]["skipped_sections"] if case == "timed" else 0
        require(
            all(
                w.startswith("SDF WARNING:") and w.endswith("TIMINGCHECK not supported.")
                for w in lines[:skipped]
            ),
            "SDF warnings",
        )
        require(
            lines[skipped:-1]
            == [expected[0], "VCD info: dumpfile raw.vcd opened for output.", *expected[1:]]
            and "$finish called at" in lines[-1],
            "readback",
        )
    func = root / "functional"
    require(sha(func / "pins.csv") == REFERENCE["pin_sha256"], "functional full exchange")
    baseline = root / "baseline/activity.vcd"
    baseline.parent.mkdir(exist_ok=True)
    require(activity.window(func / "raw.vcd", baseline) == REFERENCE["start_ps"], "original origin")
    check = collect.clock(baseline)
    require(all(REFERENCE[k] == v for k, v in check.items()), "original functional activity")
    require(sha(root / "adapted/pins.csv") == REFERENCE["pin_sha256"], "zero-delay adaptation")
    # Undo the fixture's monitor delay and compare each public edge with the
    # independent, previously registered mode-0 propagation trace.
    rows = peer_rows(root)
    recorded = (
        "ps,host,drive,pads,oe\n"
        + "".join(f"{t},{h:02x},{d:02x},{p:02x},{e:02x}\n" for t, h, d, p, e in rows)
    ).encode()
    reference = json.loads((RESULTS / "spi_modes_delay/result.json").read_text())["measurements"][
        CORNER
    ]["modes"]["0"]
    require(digest(recorded) == reference["capture_sha256"], "SDF mode-0 capture")
    decoded = decode.analyze(rows, 0)
    require(decoded["mosi"] == "03 AC 70 4D" and decoded["miso"] == "5C E2 81 36", "SPI")
    return dict(
        clocks=decoded["clocks"],
        mosi=decoded["mosi"],
        miso=decoded["miso"],
        functional_sha256=REFERENCE["pin_sha256"],
        timed_sha256=digest(recorded),
    )


def sample(root):
    pins = validate(root)
    origin = REFERENCE["start_ps"]
    aliases = alias_list((root / base.NET).read_text())
    for name in ("functional", "matched", "timed"):
        full.emit(root / name, origin, aliases if name == "timed" else None)
    control = full.suppress_pulses(root)
    counts = waveform.compare(root, origin)
    control.update(waveform.recheck(root, counts))
    simulator = subprocess.check_output(
        ["iverilog", "-V"], text=True, stderr=subprocess.STDOUT
    ).splitlines()[0]
    record = dict(
        simulator=simulator,
        firmware=SERIAL["programs"]["burst"][0],
        pins=pins,
        registered_window=REFERENCE,
        shift_ps=waveform.SHIFT,
        counts=counts,
        control=control,
        netlist=sha(root / base.NET),
        delay_manifest=sha(MANIFEST),
        sdf=DELAY["views"][CORNER],
        vcd_sha256={
            name: waveform.vcd_digest(root / name / "activity.vcd") for name in reports.CASES
        },
    )
    base.save(root / "samples.json", record)
    print(json.dumps(counts, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--run", type=Path, help="new scratch directory, requires B7_PHYSICAL")
    modes.add_argument(
        "--replay", type=Path, help="rebuild activity from saved raw simulator outputs"
    )
    modes.add_argument(
        "--estimate", type=Path, help="run five local OpenSTA estimates on prepared samples"
    )
    modes.add_argument(
        "--collect", type=Path, help="validate all five solver reports and pack results"
    )
    args = parser.parse_args()
    if args.run:
        root = args.run.resolve()
        prepare(root)
        program = inputs(root)
        for case in ("timed", "functional", "adapted", "matched"):
            simulate(root, case, program, peer_rows(root) if case == "matched" else None)
        sample(root)
    elif args.replay:
        sample(args.replay.resolve())
    else:
        root = (args.estimate or args.collect).resolve()
        record = json.loads((root / "samples.json").read_text())
        inputs(root)
        for name in reports.CASES:
            require(
                record["vcd_sha256"][name] == waveform.vcd_digest(root / name / "activity.vcd"),
                "waveform changed",
            )
        if args.estimate:
            subprocess.run(
                ["docker", "image", "inspect", reports.accounting.IMAGE],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            for case in reports.CASES:
                reports.estimate.run(root, case, reports.CORNER)
        record["power"] = reports.collect(root)
        base.save(root / "results.json", record)
        for name, entry in record["power"]["reports"].items():
            print(name, round(entry["groups_watts"]["Total"]["total"] * 1000, 6), "mW")


if __name__ == "__main__":
    main()
