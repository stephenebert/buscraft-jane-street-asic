# SPDX-License-Identifier: Apache-2.0
"""Demonstrate that the public tests catch each removed store interlock."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
CORE = (ROOT / "src/flex_core.v").read_text()
# The public bench must actually report the forbidden 0xED00 store.
EXPECTED = "received=ed expected=00"


def run():
    for name, guard in (("STOP", "!stop && "), ("watchdog", "watchdog != 1 && "),
                        ("valid instruction", "fetch_valid &&")):
        if CORE.count(guard) != 1:
            raise RuntimeError(f"Guard changed for {name}")
        with tempfile.TemporaryDirectory() as directory:
            modified = Path(directory) / "core.v"
            modified.write_text(CORE.replace(guard, ""))
            binary = Path(directory) / "negative.vvp"
            subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-DSIM",
                            "-Iexperiments/hx711_timing", "-s", "quad_public_tb", "-o", binary,
                            *sorted((ROOT / "test/models/ihp").glob("RM_IHPSG13_1P_*.v")),
                            modified, "src/flex_loader.v", "src/shared_sram.v", "src/flex_top_6.v",
                            "experiments/build7/public_tb.sv"], cwd=ROOT, check=True)
            result = subprocess.run(["vvp", binary, "+quick"], cwd=ROOT,
                                    text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if result.returncode == 0 or EXPECTED not in result.stdout:
                raise RuntimeError(f"Missing specific failure for {name}\n{result.stdout}")
            print(f"PASS caught store after removing {name} interlock")


if __name__ == "__main__":
    run()
