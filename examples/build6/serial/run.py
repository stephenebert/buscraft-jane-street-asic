# SPDX-License-Identifier: Apache-2.0
"""Assemble four independent images and exercise the public loader on RTL."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from examples.build6.serial import spi, uart
from tools.hardware_profile import profile
from tools.sram_simulation import sram_models

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def images():
    return {
        "increment": spi.increment().words,
        "crc8": spi.crc8().words,
        "rx": uart.receiver(),
        "tx": uart.transmitter(uart.VECTORS),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    dest = args.out.resolve()
    dest.mkdir(parents=True, exist_ok=False)
    programs = images()
    sizes = []
    hashes = {}
    for name, words in programs.items():
        path = dest / (name + ".hex")
        path.write_text("".join(f"{word:04x}\n" for word in words))
        sizes.append(f"+{name}={len(words)}")
        hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    sources = sram_models(ROOT) + [ROOT / p for p in profile(uart.PROFILE)["rtl_sources"]]
    subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-s", "serial_tb",
                    "-I", ROOT / "experiments/hx711_timing", "-o", "serial.vvp",
                    *sources, HERE / "serial_tb.sv"], check=True, cwd=dest)
    result = subprocess.run(["vvp", "serial.vvp", *sizes], cwd=dest,
                            stdout=subprocess.PIPE, text=True)
    (dest / "results.log").write_text(result.stdout)
    if result.returncode or "PASS serial regression" not in result.stdout:
        raise RuntimeError(result.stdout)
    (dest / "programs.json").write_text(json.dumps(hashes, indent=2) + "\n")
    print(result.stdout, end="")


if __name__ == "__main__":
    main()
