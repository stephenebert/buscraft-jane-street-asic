# SPDX-License-Identifier: Apache-2.0
"""Fast receipt checks. With --compiled, also exercise the pin recorder on a toy RTL program."""

import argparse
from pathlib import Path
import subprocess
import tempfile
import unittest

import timed


class Checks(unittest.TestCase):
    def test_peer(self):
        for raw in (b"", b"0 ff 0\n", b"0 f 0\n0 f 0\n", b"0 f 0\n3 100 0\n"):
            with self.assertRaises(ValueError):
                timed.parse_peer(raw)

    def test_capture(self):
        events = timed.parse_peer(b"0 ff 01\n1 fe 01\n3 fe 01\n")
        good = ("cycle,ps,host,drive,pads,oe,out\n"
                "0,0,ff,01,ff,00,01\n"
                "1,30000,ff,01,ff,01,01\n"
                "1,30001,fe,01,ff,01,01\n"
                "3,70001,fe,01,fe,00,01\n")
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "pins.csv"
            path.write_text(good)
            self.assertEqual(timed.check_trace(path, events, 10001),
                             dict(trace_rows=4, drive_overlap_rows=2, drive_conflict_rows=1))
            for bad in ("30000", "30002", "50000"):
                path.write_text(good.replace("30001", bad))
                with self.assertRaises(ValueError):
                    timed.check_trace(path, events, 10001)
            for bad in ("fe,01,fe,01,01", "fe,01,ff,0x,01"):
                path.write_text(good.replace("fe,01,ff,01,01", bad))
                with self.assertRaises(ValueError):
                    timed.check_trace(path, events, 10001)


def toy(repo, model):
    # WAIT for pad 0 low, set data then direction on pad 3, hold and release.
    # Fill the rest with unreachable values to exercise upper-page readback.
    words = ["8000", "1008", "b008", "2fff", "1000", "b000", "3000"]
    words += ["2bab"] * (256 - len(words)) + ["3bad"]
    image = "".join(w + "\n" for w in words)
    expected = ["operation,address,word", "25,-1,0701"]
    expected.extend(f"26,{i},{w}" for i, w in enumerate(words))
    with tempfile.TemporaryDirectory() as work:
        out = Path(work)
        ram = model / "libs/sg13cmos5l_sram/verilog"
        sources = [ram / "RM_IHPSG13_1P_core_behavioral_bm_bist.v",
                   ram / "RM_IHPSG13_1P_512x16_c2_bm_bist.v"]
        sources.extend(repo / "src" / name for name in
                       ("flex_core.v", "flex_loader.v", "shared_sram.v", "flex_top_6.v"))
        # With specify and interconnect disabled, Icarus omits the annotation call.
        subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-s", "pins_tb",
                        "-I", repo / "src", "-I", repo / "experiments/hx711_timing",
                        "-o", "rtl.vvp", *sources, timed.BENCH], cwd=out, check=True)
        (out / "image.hex").write_text(image)
        for engine in range(4):
            # Arrange two host changes exactly one ps after distinct DUT
            # changes. Include one end sentinel beyond 32-bit ps.
            last = 214750 if engine == 0 else 10000
            raw = f"0 ff 01\n100 fe 01\n104 ff 01\n105 ff 00\n{last} ff 00\n".encode()
            (out / "host.txt").write_bytes(raw)
            subprocess.run(["vvp", "rtl.vvp", "+SDF=unused", f"+ENGINE={engine}",
                            "+SIZE=257", "+DELAY_PS=10001"], cwd=out, check=True)
            timed.require((out / "readback.csv").read_text().splitlines() == expected,
                          "toy readback")
            pins = out / "pins.csv"
            result = timed.check_trace(pins, timed.parse_peer(raw), 10001)
            timed.require(result["drive_overlap_rows"] == 0, "toy overlap")
            times = [int(line.split(",")[1]) for line in pins.read_text().splitlines()[1:]]
            timed.require(times[2:6] == [2090000, 2090001, 2110000, 2110001], "missing edge")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=timed.HERE.parents[2])
    parser.add_argument("--compiled", type=Path)
    args = parser.parse_args()
    if args.compiled:
        toy(args.source.resolve(), args.compiled.resolve())
    unittest.main(argv=["test_timed.py"])
