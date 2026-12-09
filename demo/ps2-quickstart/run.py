#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Assemble one PS/2 byte, run it on Buscraft RTL, and decode the pins."""

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from experiments.postfreeze_protocols.decode import decode_ps2
from tools.sram_simulation import bind_fixture
from tools.ps2_program import ps2_device_program
from tools.hardware_profile import WIDE


def byte_value(text):
    try:
        byte = int(text, 16 if text.lower().startswith("0x") else 10)
    except ValueError:
        raise argparse.ArgumentTypeError("use a decimal byte or a hex byte like 0xA5") from None
    if not 0 <= byte <= 255:
        raise argparse.ArgumentTypeError("byte must be between 0 and 255")
    return byte


def tool_path(command):
    path = shutil.which(command)
    if path is None:
        raise ValueError(f"Cannot find {command}. Put Icarus Verilog's iverilog and vvp on PATH "
                         "or pass their paths with --iverilog and --vvp.")
    return str(Path(path).absolute())


def run_step(command, output, log_name):
    log = output / log_name
    try:
        with log.open("w") as stream:
            result = subprocess.run(command, cwd=output, stdout=stream,
                                    stderr=subprocess.STDOUT, timeout=30)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Timed out after 30 seconds. See {log}.") from None
    if result.returncode:
        raise RuntimeError(f"{Path(command[0]).name} exited {result.returncode}. See {log}.")


def quickstart(byte, bad_parity, output, iverilog, vvp, profile=WIDE):
    program = ps2_device_program(byte, parity_error=bad_parity, profile=profile)
    (output / "program.hex").write_text("".join(f"{word:04x}\n" for word in program.words))

    original = ROOT / "experiments/postfreeze_protocols/bench.v"
    bench, sources = bind_fixture(ROOT, original, output, profile)
    if profile == WIDE:
        # The shared fixture uses picoseconds. Change only the bound copy.
        source = bench.read_text()
        if source.count("always #12500 clk") != 1:
            raise ValueError("Unexpected PS/2 fixture clock")
        bench.write_text(source.replace("always #12500 clk", "always #10000 clk"))
    run_step([iverilog, "-g2012", "-DFUNCTIONAL", "-s", "postfreeze_protocol_tb",
              "-I", str(ROOT / "experiments/hx711_timing"), "-o", "rtl.vvp",
              *map(str, sources), str(bench)], output, "compile.log")
    run_step([vvp, "rtl.vvp", "+IMAGE=program.hex", "+TRACE=pins.csv", "+ENGINE=0",
              f"+WORDS={len(program.words)}", "+PREINHIBIT_US=0", "+MIDINHIBIT_US=0",
              "+HORIZON_US=1200"], output, "simulation.log")

    trace = output / "pins.csv"
    decoded = decode_ps2(trace)
    (output / "decoded.json").write_text(json.dumps(decoded, indent=2) + "\n")
    status = re.search(r"^FINAL .* running=(\d+) paused_or_done=(\d+) fault=(\d+)$",
                       (output / "simulation.log").read_text(), re.MULTILINE)
    # PAUSE leaves the running bit high while the program waits for RESUME.
    if status is None or status.groups() != ("1", "1", "0"):
        raise RuntimeError("The engine did not finish paused and fault-free. See simulation.log.")

    expected_errors = ["parity"] if bad_parity else []
    if (decoded["byte"] != byte or decoded["errors"] != expected_errors
            or not decoded.get("final_idle") or not decoded.get("final_released")):
        raise RuntimeError(f"Unexpected decode. Got byte {decoded['byte']!r} and "
                           f"errors {decoded['errors']}. See decoded.json.")

    bits = decoded["bit_string"]
    print(f"Decoded 0x{decoded['byte_hex']} from the pins ({len(program.words)} instruction words).")
    print("Start | Data (least significant bit first) | Parity | Stop")
    print(f"{bits[0]:^5} | {bits[1:9]:^34} | {bits[9]:^6} | {bits[10]:^4}")
    if bad_parity:
        print("Decoder rejected the frame for wrong parity, as expected.")
    else:
        print("Decoder accepted the frame with odd parity.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware-profile", choices=(WIDE, "flex-sram-512", "flex-v3"), default=WIDE)
    parser.add_argument("--byte", type=byte_value, default=0xA5, help="payload byte (default 0xA5)")
    parser.add_argument("--bad-parity", action="store_true", help="flip parity and expect rejection")
    parser.add_argument("--output", type=Path, help="new output directory (default under build/)")
    parser.add_argument("--iverilog", default="iverilog", help="Icarus compiler executable")
    parser.add_argument("--vvp", default="vvp", help="Icarus runtime executable")
    args = parser.parse_args()

    try:
        iverilog, vvp = tool_path(args.iverilog), tool_path(args.vvp)
        if args.output is None:
            build = ROOT / "build"
            build.mkdir(exist_ok=True)
            output = Path(tempfile.mkdtemp(prefix="ps2-quickstart-", dir=build))
        else:
            output = args.output.resolve()
            output.mkdir(parents=True, exist_ok=False)
        print(f"Run files in {output}", flush=True)
        quickstart(args.byte, args.bad_parity, output, iverilog, vvp, args.hardware_profile)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"PS/2 quickstart failed. {error}\n")


if __name__ == "__main__":
    main()
