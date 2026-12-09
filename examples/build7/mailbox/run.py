# SPDX-License-Identifier: Apache-2.0
"""Test the bridge under early requests, wait for publication and ACK, and corrupt the address."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from examples.build7.bridge.baseline import spi_target, uart_forwarder
from examples.build7.bridge.firmware import DATA, PROFILE
from examples.build7.mailbox.busy import observer
from examples.build7.mailbox.decode import decode
from tools.hardware_profile import profile
from tools.sram_simulation import sram_models

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    out = parser.parse_args().out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    loader = ROOT / "experiments/hx711_timing/loader_tasks.vh"
    sources = sram_models(ROOT) + [ROOT / p for p in profile(PROFILE)["rtl_sources"]]
    sources.append(HERE / "mailbox_tb.sv")
    subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-s", "mailbox_tb", "-I",
                    loader.parent, "-o", out / "sim.vvp", *sources], check=True)
    summary = {
        "model": "Build 7 functional RTL, 50 MHz",
        "sources": {str(p.relative_to(ROOT)): sha(p) for p in sources +
                    [loader, HERE / "busy.py", HERE / "decode.py", HERE / "run.py",
                     HERE.parent / "bridge/baseline.py", HERE.parent / "bridge/firmware.py", HERE.parent / "bridge/decode.py"]},
        "images": {}, "cases": [],
    }
    for mode in ("fixed", "ack", "wrong-address"):
        programs = {"busy": observer(), "spi": spi_target(),
                    "uart": uart_forwarder(DATA ^ (0x100 if mode == "wrong-address" else 0))}
        lengths = [f"+N{i}={len(image)}" for i, image in zip((0, 2, 3), programs.values())]
        for phase in range(4):
            for gap in (25, 250, 625) if mode != "wrong-address" else (25,):
                folder = out / f"{mode}-{phase}-{gap}"
                folder.mkdir()
                for name, words in programs.items():
                    path = folder / f"{name}.hex"
                    path.write_text("".join(f"{w:04x}\n" for w in words))
                    key = "uart-wrong" if mode == "wrong-address" and name == "uart" else name
                    summary["images"][key] = {"words": len(words), "sha256": sha(path)}
                with (folder / "run.log").open("w") as log:
                    ret = subprocess.run(["vvp", out / "sim.vvp", *lengths, f"+PHASE={phase}",
                                          f"+GAP={gap}", f"+ACK={int(mode != 'fixed')}"],
                                         cwd=folder, stdout=log, stderr=subprocess.STDOUT)
                if ret.returncode:
                    raise RuntimeError((folder / "run.log").read_text()[-1000:])
                path = folder / "pins.csv"
                result = decode(path, mode, phase, gap)
                summary["cases"].append(dict(mode=mode, phase=phase, gap=gap,
                                             capture_sha256=sha(path), **result))
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"{len(summary['cases'])} mailbox tests passed. See {out / 'summary.json'}")


if __name__ == "__main__":
    main()
