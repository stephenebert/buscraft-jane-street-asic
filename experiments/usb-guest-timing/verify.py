# SPDX-License-Identifier: Apache-2.0
"""Check Linux outcomes, callback timing and USB pins from the eight local boots."""

from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from experiments.build7.usb_device import audit  # noqa: E402
from experiments.build7.usb_device.linux.check import validate  # noqa: E402

if not __debug__:
    raise RuntimeError("Verification requires assertions")

# Each tuple is the model, pause state, added wall delay, initial descriptor timeout.
CASES = {
    "rtl-a": ("rtl", False, 0, 5000),
    "rtl-b": ("rtl", False, 0, 5000),
    "rtl-paused": ("rtl", True, 0, 5000),
    "late": ("rtl", False, 5500, 5000),
    "late-paused": ("rtl", True, 5500, 5000),
    "late-extended": ("rtl", False, 5500, 8000),
    "gates": ("gates", False, 0, 5000),
    "gates-paused": ("gates", True, 0, 5000),
}


def decode(case, records, original, temp):
    model, paused, delay, timeout = CASES[case]
    guest = records.read(case + "/guest.log")
    pins = records.read(case + "/pins.csv")
    times = json.loads(records.read(case + "/timing.json"))
    lines = [line.rstrip() for line in guest.decode("ascii").splitlines()]
    kernel = next(line for line in lines if line.startswith("Kernel command line:"))
    assert kernel.endswith(
        "printk.time=0"
        if timeout == 5000
        else f"usbcore.initial_descriptor_timeout={timeout}"
    )
    reference = original.read("guest-" + model + "/pins.csv")
    prefix = "guest-" + model + "/guest/"
    requests = json.loads(original.read(prefix + "stream.json"))
    urbs = [r["setup"] for r in requests if r["source"] == "usbip"]
    stop = "FAIL expected EP0 errno=11" in lines
    if stop:
        assert lines[-3:] == [
            "MON S -115 " + urbs[0],
            "URB 1 " + urbs[0],
            "FAIL expected EP0 errno=11",
        ]
        assert len(times) == 1 and not any(line.startswith("CONFIG ") for line in lines)
        # Closing the simulator adds one final idle row 4 us after the request.
        before_close, last = pins.rstrip().rsplit(b"\n", 1)
        assert reference.startswith(before_close + b"\n")
        assert last == b"463910000,0,2,06,6c"
    else:
        stream = json.loads(records.read(case + "/stream.json"))
        validate(lines, stream)
        assert stream == requests and pins == reference and len(times) == 5
    path = temp / "pins.csv"
    path.write_bytes(pins)
    packets = audit.audit(path)
    assert all(p["valid"] and p.get("turnaround_ok", True) for p in packets)
    assert len(packets) == (15 if stop else 69)
    assert sum(r["sender"] == "device" for r in packets) == (5 if stop else 23)
    now = 0
    for i, event in enumerate(times):
        assert event["setup"] == urbs[i] and event["urb"] == i + 1
        assert event["start_ps"] == now and event["wall_ns"] > 0
        now += event["sim_ps"]
        assert now == [459910000, 1091110000, 1438630000, 1899350000, 2070696667][i]
    assert times[0]["wall_ns"] >= delay * 1_000_000
    return dict(
        model=model,
        paused=paused,
        extra_ms=delay,
        descriptor_ms=timeout,
        outcome="relay stopped" if stop else "configured",
        packets=len(packets),
        wall_ns=[r["wall_ns"] for r in times],
        guest_sha256=sha256(guest).hexdigest(),
        pins_sha256=sha256(pins).hexdigest(),
    )


def inspect(file):
    with (
        TemporaryDirectory() as tmp,
        ZipFile(file) as z,
        ZipFile(ROOT / "results/build7/usb_device/captures.zip") as orig,
    ):
        return {case: decode(case, z, orig, Path(tmp)) for case in CASES}


if __name__ == "__main__":
    results = inspect(HERE / "captures.zip")
    assert results == json.loads((HERE / "results.json").read_text())
    for case, r in results.items():
        print(case, r["outcome"], "wall ms", [round(t / 1e6, 2) for t in r["wall_ns"]])
