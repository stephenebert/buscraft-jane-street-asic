#!/usr/bin/env python3
"""Upload a 32-byte UART transmitter to each SRAM engine and decode its public pin."""
import argparse
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "demo/asic-bringup")]
from diagnostic_host import SramLink
from experiments.flexibility.run import decode_uart
from experiments.identity_host.run import RTL
from tools.diagnostic_upload import upload_verified_program
from tools.hardware_profile import SRAM, profile
from tools.protocol_program import Assembler
from tools.sram_simulation import bind_fixture, sram_models
from tools.uart_program import uart_program


def compile_rtl(compiler, output, top, bench, sources):
    binary = output / (top + ".vvp")
    subprocess.run([compiler, "-g2012", "-DFUNCTIONAL", "-s", top,
                    "-I", ROOT / "experiments/hx711_timing", "-o", binary,
                    *sources, bench], check=True)
    return binary


def check(output, compiler, runtime):
    model_sources = sram_models(ROOT) + [ROOT / f for f in profile(SRAM)["rtl_sources"]]
    public = compile_rtl(compiler, output, "sram_public_tb", ROOT / "experiments/sram512/public_tb.sv", model_sources)
    subprocess.run([runtime, public], check=True)
    bridge, sources = bind_fixture(ROOT, ROOT / "experiments/identity_host/bridge.v", output)
    binary = compile_rtl(compiler, output, "identity_host_bridge", bridge, sources)
    period = 16
    receipts = []
    for engine in (0, 1):
        case = output / f"engine{engine}"
        case.mkdir()
        # Distinct payloads expose accidental bank reuse; each program crosses address 255.
        payload = bytes((17 * i + engine) & 255 for i in range(32))
        assembler = Assembler(SRAM)
        assembler.emit(*uart_program(payload, period, SRAM))
        program = assembler.finish()
        rtl = RTL(runtime, binary, case)
        try:
            link = SramLink(lambda byte: rtl.call(0, byte), lambda: rtl.call(2)[0],
                            lambda ticks: rtl.call(1, ticks))
            selected = link.engine(engine)
            receipt = upload_verified_program(selected, program)
            transport = receipt["transport_receipt"]
            if (transport["words_verified"] != len(program.words) or transport["slots_verified"] != 512
                    or transport["invalid_tail_verified"] != 512 - len(program.words)):
                raise ValueError("program or invalid SRAM tail failed verification")
            selected.start()
            rtl.call(1, (len(payload) + 1) * 11 * period)
            status = selected.status()
            if status["running"] or status["fault"] or status["loader_error"]:
                raise ValueError(f"unexpected status after the UART transfer: {status}")
        finally:
            rtl.close()
        with (case / "pins.csv").open() as f:
            # The reusable decoder samples pin 4. Normalize the selected physical pin.
            shift = 4 if engine == 0 else 0
            rows = [(int(r["uio_out"]) << shift, int(r["uio_oe"]) << shift) for r in csv.DictReader(f)]
        decoded, _ = decode_uart(rows, period)
        if decoded != payload:
            raise ValueError(f"engine {engine}: decoded {decoded.hex()}, expected {payload.hex()}")
        receipts.append({"engine": engine, "words": len(program.words), "payload_hex": decoded.hex(),
                         "status": status, "upload": receipt})
        print(f"Engine {engine}: decoded {len(decoded)} bytes from {len(program.words)} words; all 512 slots verified.")
    (output / "verified.json").write_text(json.dumps(receipts, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="new output directory (default under build/)")
    args = parser.parse_args()
    compiler, runtime = shutil.which("iverilog"), shutil.which("vvp")
    if not compiler or not runtime:
        parser.error("Install Icarus Verilog and put iverilog and vvp on PATH.")
    if args.output:
        output = args.output.resolve()
        output.mkdir(parents=True, exist_ok=False)
    else:
        build = ROOT / "build"
        build.mkdir(exist_ok=True)
        output = Path(tempfile.mkdtemp(prefix="sram-loader-", dir=build))
    check(output, compiler, runtime)
    print(f"Readback and pin traces: {output}")


if __name__ == "__main__":
    main()
