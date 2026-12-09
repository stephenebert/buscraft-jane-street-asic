#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise a public ULX3S connector model, then synthesize and route it offline."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

from examples.build6.decode import sensor, spi, uart, require
from examples.build6.run import CASES, REQUESTS, simulate

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LOGIC = [
    ROOT / "src" / f for f in ("flex_core.v", "flex_loader.v", "shared_sram.v", "flex_top_6.v")
]
WRAPPER = HERE / "ulx3s.v"
PINS = HERE.parent / "ulx3s-mcp" / "pin-map.json"
TASKS = ROOT / "experiments/hx711_timing/loader_tasks.vh"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n")


def constraints(out):
    pins = {}
    route = ["GP4", "GN4", "GP5", "GN5", "GP18", "GN18", "GP19", "GN19"]
    lines = [
        'FREQUENCY PORT "clk25" 25 MHZ;',
        "SYSCONFIG CONFIG_IOVOLTAGE=3.3 SLAVE_SPI_PORT=DISABLE "
        "MASTER_SPI_PORT=ENABLE SLAVE_PARALLEL_PORT=DISABLE;",
    ]
    for pin in json.loads(PINS.read_text())["signals"]:
        name = pin["signal"].replace("loader_data[", "ui[").replace("status[", "uo[")
        if pin["board_net"] in route:
            name = f'pad[{route.index(pin["board_net"])}]'
            pin["direction"] = "inout"
        pin["signal"] = name
        pins[name] = pin
        pull = "DOWN" if name in ("reset_n", "shutdown") else "NONE"
        drive = "" if pin["direction"] == "input" else " DRIVE=4 SLEWRATE=SLOW"
        lines.extend(
            [
                f'LOCATE COMP "{name}" SITE "{pin["ball"]}";',
                f'IOBUF PORT "{name}" IO_TYPE=LVCMOS33 PULLMODE={pull}{drive};',
            ]
        )
    require(len(pins) == len({p["ball"] for p in pins.values()}) == 32, "pin aliases")
    (out / "board.lpf").write_text("\n".join(lines) + "\n")
    save(out / "pins.json", pins)
    return pins


def check_trace(dest):
    pads, enables = bytearray(), bytearray()
    for n, row in enumerate((dest / "pads.csv").read_text().splitlines()):
        tick, bits = row.split(",")
        if n == 0:
            start = int(tick)
        require(int(tick) == start + n * 20000, "incorrect 50 MHz sample spacing")
        require(
            len(bits) == 8 and set(bits[:4] + bits[5:]) <= {"0", "1"} and bits[4] in "01z",
            "floating or contended drive",
        )
        # Pin 3 floats between selections. The decoder checks only this
        # output enable, inferred from the connector at the edge of the model.
        enables.append(0 if bits[4] == "z" else 1 << 3)
        pads.append(int(bits.replace("z", "0"), 2))
    require(len(pads) == 48440, "truncated waveform")
    words, alarms = sensor(pads, dest.name == "stale")
    replies, samples = spi(pads, enables, REQUESTS)
    frames = uart(pads)
    bad = [
        i
        for i, (request, crc) in enumerate(zip(REQUESTS, replies))
        if (frames[2 * i][1], frames[2 * i + 1][1]) != (request, crc)
    ]
    if dest.name == "wrong-address":
        require(len(bad) == 13 and all(v == 0 for _, v in frames), "broken address control")
    else:
        require(not bad, "wrong UART payload")
    simultaneous = [
        t
        for i, edges in enumerate(samples)
        for t in edges
        for on, off in alarms
        if on <= t < off and frames[2 * i][0] <= t < frames[2 * i][0] + 400
    ]
    if dest.name == "stale":
        require(simultaneous, "missing simultaneous replies")
    return (pads, enables), dict(
        words=words,
        alarms=alarms,
        spi_crc=bytes(replies).hex(),
        uart=bytes(v for _, v in frames).hex(),
        bad_pairs=len(bad),
        simultaneous_samples=simultaneous,
        waveform_sha256=digest(dest / "pads.csv"),
    )


def audit(out, pins):
    timing = json.loads((out / "timing.json").read_text())
    top = json.loads((out / "routed.json").read_text())["modules"]["top"]
    cells = top["cells"]
    ios = {name.removesuffix("$tr_io"): c for name, c in cells.items() if c["type"] == "TRELLIS_IO"}
    require(set(ios) == set(pins), "routed pin inventory")
    dirs = {"input": "INPUT", "output": "OUTPUT", "inout": "BIDIR"}
    suite = Path(shutil.which("nextpnr-ecp5")).parent.parent
    package = json.loads((suite / "share/trellis/database/ECP5/LFE5U-85F/iodb.json").read_text())[
        "packages"
    ]["CABGA381"]
    levels = [cells["$PACKER_GND"]["connections"]["F"], cells["$PACKER_VCC"]["connections"]["F"]]
    for name, cell in ios.items():
        attr = cell["attributes"]
        require(
            attr["LOC"] == pins[name]["ball"]
            and attr["IO_TYPE"] == "LVCMOS33"
            and attr["NEXTPNR_BEL"],
            name,
        )
        require(cell["parameters"]["DIR"] == dirs[pins[name]["direction"]], name)
        site = package[pins[name]["ball"]]
        require(attr["NEXTPNR_BEL"] == f"X{site['col']}/Y{site['row']}/PIO{site['pio']}", name)
        if "constant" in pins[name]:
            require(cell["connections"]["I"] == levels[pins[name]["constant"]], name)
        if name.startswith("pad["):
            require(cell["connections"]["T"] not in levels, name)
            require(all(len(cell["connections"][k]) == 1 for k in "IOT"), name)
    require(len(timing["fmax"]) == 1, "unexpected clock count")
    (fmax,) = timing["fmax"].values()
    require(abs(fmax["constraint"] - 50) < 1e-4 and fmax["achieved"] >= 50, "clock target")
    used = {k: v["used"] for k, v in timing["utilization"].items() if v["used"]}
    require(used["DP16KD"] == 5 and used["EHXPLLL"] == 1, "expected five EBRs and one PLL")
    require(
        "Derived frequency constraint of 50.0 MHz" in (out / "route.log").read_text(),
        "PLL-derived clock",
    )
    return dict(fmax_mhz=fmax, resources=used, mapped_pins=len(ios))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--simulation-only", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    sources = LOGIC + [
        WRAPPER,
        HERE / "bench.sv",
        HERE / "word_checks.vh",
        PINS,
        TASKS,
        HERE / "build.py",
        ROOT / "examples/build6/decode.py",
        ROOT / "examples/build6/run.py",
        ROOT / "examples/build6/firmware.py",
        ROOT / "experiments/hx711_monitor/firmware.py",
        ROOT / "experiments/hx711_timing/firmware.py",
        ROOT / "tools/protocol_program.py",
    ]
    inputs = {str(p.relative_to(ROOT)): digest(p) for p in sources}
    commands = []

    def run(log, command):
        commands.append([str(a) for a in command])
        save(out / "commands.json", commands)
        with (out / (log + ".log")).open("w") as f:
            subprocess.run(command, cwd=out, stdout=f, stderr=subprocess.STDOUT, check=True)

    pins = constraints(out)
    run(
        "compile",
        [
            "iverilog",
            "-g2012",
            "-I",
            TASKS.parent,
            "-I",
            HERE,
            "-s",
            "board_test",
            "-o",
            "parallel.vvp",
            *LOGIC,
            WRAPPER,
            HERE / "bench.sv",
        ],
    )
    results = {}
    for case in CASES:
        sizes = simulate(out, case)
        (pads, enables), row = check_trace(out / case)
        if case == "healthy":
            reference, expected_oe = pads, enables
        else:
            mask = 0xED if case == "stale" else 0x7F
            require(
                enables == expected_oe
                and all(((a ^ b) & mask) == 0 for a, b in zip(pads, reference)),
                "unrelated pad changed",
            )
        results[case] = dict(words_per_engine=sizes, **row)
        print(case, row["words"], row["bad_pairs"], row["simultaneous_samples"], flush=True)
        events = (out / case / "run.log").read_text()
        for e in range(4):
            require(
                f"PASS engine {e} profile 0701 ADD16=1401 CRC16=4b37" in events,
                "missing 16-bit check",
            )
        require("PASS board startup" in events, "missing board checks")
        results[case]["word_checks_passed"] = 4
        results[case]["program_sha256"] = [digest(out / case / f"e{e}.hex") for e in range(4)]
    for path in sources:
        require(
            inputs[str(path.relative_to(ROOT))] == digest(path), "input changed during simulation"
        )
    save(out / "simulation.json", dict(inputs=inputs, results=results))
    if args.simulation_only:
        return
    run(
        "pll",
        [
            "ecppll",
            "-i",
            "25",
            "-o",
            "50",
            "--internal_feedback",
            "-n",
            "ulx3s_pll",
            "--clkin_name",
            "clk25",
            "--clkout0_name",
            "clk50",
            "-f",
            "pll50.v",
        ],
    )

    def quote(p):
        return '"' + str(p).replace("\\", "\\\\").replace('"', '\\"') + '"'

    (out / "synth.ys").write_text(
        "read_verilog -sv "
        + " ".join(map(quote, LOGIC + [WRAPPER]))
        + " pll50.v\nsynth_ecp5 -top ulx3s_quad -json synth.json\ncheck -assert\nstat\n"
    )
    run("synthesis", ["yosys", "-s", "synth.ys"])
    run(
        "route",
        [
            "nextpnr-ecp5",
            "--85k",
            "--package",
            "CABGA381",
            "--speed",
            "6",
            "--json",
            "synth.json",
            "--lpf",
            "board.lpf",
            "--freq",
            "50",
            "--seed",
            "1",
            "--textcfg",
            "routed.config",
            "--write",
            "routed.json",
            "--report",
            "timing.json",
            "--detailed-timing-report",
        ],
    )
    report = audit(out, pins)
    report["tool_sha256"] = {
        name: digest(Path(shutil.which(name)).resolve())
        for name in ("iverilog", "vvp", "ecppll", "yosys", "nextpnr-ecp5", "ecppack")
    }
    run("pack", ["ecppack", "--compress", "routed.config", "ulx3s-quad.bit"])
    for path in sources:
        require(inputs[str(path.relative_to(ROOT))] == digest(path), "input changed during build")
    shutil.copyfile(HERE.parent / "ulx3s" / "THIRD_PARTY.md", out / "THIRD_PARTY.md")
    save(
        out / "result.json",
        dict(
            simulation_sha256=digest(out / "simulation.json"),
            timing_sha256=digest(out / "timing.json"),
            scope="FPGA RTL simulation and routed internal timing",
            inputs=inputs,
            **report,
            bitstream_sha256=digest(out / "ulx3s-quad.bit"),
        ),
    )
    print(report["fmax_mhz"], report["resources"])


if __name__ == "__main__":
    main()
