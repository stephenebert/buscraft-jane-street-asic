# SPDX-License-Identifier: Apache-2.0
"""Match the in-chip clock observations to the recorded pin streams."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
EXP = HERE.parent
sys.path.insert(0, str(EXP / "wire-delay"))
import wire_delay as wire

# Paths relative to experiments/. The clock arc is from clk to clkbuf_regs_0_clk.A.
BENCHES = {
    "four-readers/readers.sv": ("dut", [""]),
    "matched-reader/reader.sv": ("dut", ["one", "four"]),
    "live-reload/timing/timed.sv": ("bench.dut", ["control", "swap"]),
}
EDGES = {"fast": [116, 104], "typ": [156, 134], "slow": [223, 194]}


def digest(data):
    return sha256(data).hexdigest()


def check():
    data = json.loads((HERE / "observations.json").read_bytes())
    meta = wire.MANIFEST.read_bytes()
    wire.require(digest(meta) == wire.MANIFEST_SHA, "delay inventory changed")
    views = json.loads(meta)["views"]
    guard = (EXP / "wire-delay/wire_guard.vh").read_text()
    wire.require(digest(guard.encode()) == data["guard_sha256"], "clock guard changed")
    wire.require(set(data["runs"]) == set(BENCHES), "bench inventory")
    count = 0
    for source, (dut, labels) in BENCHES.items():
        bench = EXP / source
        record = data["runs"][source]
        # The first batch used an inline guard. The portable runner adds
        # whitespace around the same block when preparing a fresh copy.
        raw = bench.read_text()
        actual = raw.replace("endmodule", guard.replace("dut.", dut + ".") + "\nendmodule")
        wire.require(digest(actual.encode()) == record["bench_sha256"], source)
        wire.require(wire.instrument(raw, dut).split() == actual.split(), "guard mismatch")
        with ZipFile(bench.parent / "captures.zip") as packet:
            expected = {}
            for name, view in views.items():
                rise_fall = EDGES[name.split("_")[1]]
                for label in labels:
                    key = f"{name}/{label}" if label else name
                    if label:
                        entry = key + ("/edges.txt" if dut == "bench.dut" else "/events.txt")
                    else:
                        entry = key + ".txt"
                    expected[key] = dict(
                        source_sdf=view["adapted"],
                        runtime_sdf=wire.WIRE_PS_SHA[name],
                        clock_ps=rise_fall,
                        trace_sha256=digest(packet.read(entry)),
                    )
                    count += 1
            wire.require(record["observations"] == expected, source + " measurements")
    wire.require(count == 15, "incomplete run")
    print(f"PASS  {count} clock-wire observations matched to the recorded pin traces.")


if __name__ == "__main__":
    check()
