"""Compare complete mode-3 SPI transactions on production and candidate RTL."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from experiments.prepared_bit.candidate import edge_shift, materialize  # noqa: E402
from tools import protocol_program as isa  # noqa: E402


def spi_image(prepared, *, send_early=False):
    # Clock 0, MISO 1, chip select 3. The target only drives while selected.
    program = [
        isa.out(0),
        isa.wait_pin(3, 0),
        isa.direction(2),
        isa.load(isa.reverse_byte(0xAA)),
        isa.count(8),
    ]
    first_bit = len(program)
    if send_early:
        if prepared:
            raise ValueError("early output is the production firmware control")
        program.extend([isa.shift(1), isa.wait_pin(0, 0), isa.wait_pin(0, 1)])
    elif prepared:
        program.append(edge_shift(0, 0, 1))
    else:
        program.extend([isa.wait_pin(0, 0), isa.shift(1), isa.wait_pin(0, 1)])
    program.extend(
        [isa.loop(first_bit), isa.wait_pin(3, 1), isa.direction(0), isa.jump(1)]
    )
    return program


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    compiler = os.getenv("IVERILOG", "iverilog")
    sim = os.getenv("VVP", "vvp")
    summary = {}

    def execute(label, cmd):
        proc = subprocess.run(
            cmd,
            cwd=out,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=300,
        )
        (out / (label + ".log")).write_text(proc.stdout)
        if proc.returncode:
            raise RuntimeError(f"{label} failed. See {out}/{label}.log")
        return proc.stdout

    candidate = materialize(out / "flex_core.v")
    for name, core in (
        ("baseline", ROOT / "hardware/build3/src/flex_core.v"),
        ("candidate", candidate),
    ):
        prepared = name == "candidate"
        binary = out / (name + ".vvp")
        hexfile = out / (name + ".hex")
        words = spi_image(prepared)
        hexfile.write_text("".join(f"{w:04x}\n" for w in words))
        execute(
            name + "-compile",
            [
                compiler,
                "-g2012",
                "-s",
                "spi_edge_tb",
                "-o",
                binary,
                core,
                ROOT / "hardware/build3/src/flex_loader.v",
                ROOT / "hardware/build3/src/flex_top.v",
                HERE / "spi_tb.v",
            ],
        )
        for delay in (0, 10):
            label = f"{name}-{delay}"
            log = execute(
                label,
                [
                    sim,
                    binary,
                    f"+IMAGE={hexfile}",
                    f"+WORDS={len(words)}",
                    f"+IN_NS={delay}",
                    f"+OUT_NS={delay}",
                ],
            )
            m = re.search(
                r"RESULT frames=4 bits=32 phases=25 worst_ns=([\d.]+) misses_100ns=(\d+)",
                log,
            )
            if not m:
                raise RuntimeError(f"incomplete observation in {label}")
            summary[label] = dict(
                worst_ns=float(m[1]),
                misses_100ns=int(m[2]),
                frames=4,
                transitions=32,
                sampled_phases=25,
                io_delay_ns_each_way=delay,
                image_words=len(words),
                core_sha256=hashlib.sha256(core.read_bytes()).hexdigest(),
            )
        log = execute(
            name + "-5mhz",
            [
                sim,
                binary,
                f"+IMAGE={hexfile}",
                f"+WORDS={len(words)}",
                "+IN_NS=10",
                "+OUT_NS=10",
                "+FIXED_RATE",
            ],
        )
        samples = re.findall(r"^BYTE phase=(\d+) observed=([a-f0-9]{2})$", log, re.M)
        if [int(phase) for phase, _ in samples] != list(range(25)):
            raise RuntimeError("missing SPI frame phase")
        wrong = [int(phase) for phase, word in samples if word != "aa"]
        summary[name + "-5mhz"] = dict(
            frames=25, corrupt_frames=len(wrong), corrupt_phases_ns=wrong
        )
    controller = out / "control.vvp"
    early = spi_image(False, send_early=True)
    early_hex = out / "early.hex"
    early_hex.write_text("".join(f"{w:04x}\n" for w in early))
    log = execute(
        "baseline-5mhz-send-early",
        [
            sim,
            out / "baseline.vvp",
            f"+IMAGE={early_hex}",
            f"+WORDS={len(early)}",
            "+IN_NS=10",
            "+OUT_NS=10",
            "+FIXED_RATE",
            "+SAMPLE_ONLY",
        ],
    )
    samples = re.findall(r"^BYTE phase=(\d+) observed=([a-f0-9]{2})$", log, re.M)
    if [int(phase) for phase, _ in samples] != list(range(25)):
        raise RuntimeError("missing early-output phase")
    summary["baseline-5mhz-send-early"] = dict(
        frames=25,
        corrupt_frames=sum(word != "aa" for _, word in samples),
        waveform_constraint="only the master's samples are checked",
    )
    execute(
        "control-compile",
        [
            compiler,
            "-g2012",
            "-s",
            "edge_control_tb",
            "-o",
            controller,
            candidate,
            HERE / "core_tb.v",
        ],
    )
    msg = execute("control", [sim, controller])
    if "4056 reserved encodings" not in msg:
        raise RuntimeError("missing control verdict")
    summary["controls"] = msg.splitlines()[0]
    (out / "results.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    if (
        summary["candidate-10"]["misses_100ns"]
        or not summary["baseline-10"]["misses_100ns"]
        or summary["candidate-5mhz"]["corrupt_frames"]
        or not summary["baseline-5mhz"]["corrupt_frames"]
    ):
        raise SystemExit("budget does not distinguish the two implementations")


if __name__ == "__main__":
    main()
