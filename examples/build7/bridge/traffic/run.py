# SPDX-License-Identifier: Apache-2.0
"""Run both 256-frame streams and the short-select sweep on Build 7 RTL."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from examples.build7.bridge import firmware
from examples.build7.bridge.traffic.decode import check
from tools.hardware_profile import profile
from tools.sram_simulation import sram_models

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def simulate(out):
    loader = ROOT / "experiments/hx711_timing"
    logic = [ROOT / p for p in profile(firmware.PROFILE)["rtl_sources"]]
    sources = sram_models(ROOT) + logic + [HERE / "traffic.sv"]
    subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-s", "traffic", "-I", loader,
                    "-o", out / "sim.vvp", *sources], check=True)
    spi, uart = firmware.spi_target(), firmware.uart_forwarder(firmware.DATA)
    for kind, words in [("spi", spi), ("uart", uart)]:
        (out / (kind + ".hex")).write_text("".join(f"{word:04x}\n" for word in words))
    with (out / "run.log").open("w") as log:
        subprocess.run(["vvp", out / "sim.vvp", f"+N2={len(spi)}", f"+N3={len(uart)}"],
                       cwd=out, stdout=log, stderr=subprocess.STDOUT, check=True)
    return sources + [loader / "loader_tasks.vh", HERE / "run.py", HERE / "decode.py",
                      HERE.parent / "decode.py", HERE.parent.parent / "mailbox/decode.py",
                      HERE.parent / "firmware.py"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out.resolve()
    out.mkdir(parents=True)
    inputs = simulate(out)
    result = {"model": "Build 7 RTL", "results": check(out / "pins.csv"),
              "sources": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in inputs},
              "sha256": {p: hashlib.sha256((out / p).read_bytes()).hexdigest()
                         for p in ("spi.hex", "uart.hex", "pins.csv")}}
    (out / "summary.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(result["results"])


if __name__ == "__main__":
    main()
