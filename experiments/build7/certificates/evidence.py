# SPDX-License-Identifier: Apache-2.0
"""Bind static windows to routed program images and recorded pin changes."""
import csv
import hashlib
import json
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from .analyze import require

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "results/build7/certificates"
BASE = "5b0fc016690d98e8e50666a972ed0552d896818a"
NETLIST = "40024a5bec0fa2cfe1d11029f039886842481fe253c1084cf4a7499563140f4a"
VIEWS = ("fast_1p32V_m40C", "typ_1p20V_25C", "slow_1p08V_125C")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_hash(data, expected):
    require(sha(data) == expected, f"hash mismatch, expected {expected}")
    return data


def word_hash(words):
    return sha("".join(f"{word:04x}\n" for word in words).encode())


def inputs():
    files = ["src/" + name + ".v" for name in
             ("flex_core", "shared_sram", "flex_top_6", "flex_loader")]
    files += ["experiments/build6/bench/alternating.hex",
              "experiments/build7/timing_audit/result.json",
              "experiments/build7/packets/usb/receipt.json",
              "experiments/build7/packets/usb/captures.zip"]
    rel = ["hx711-bound.json", "hx711-sdf.json", "concurrent.json", "history.json",
           "census/delay-inputs.json", "can_transceiver/receipt.json",
           "certificates/prior-captures.zip", "certificates/uart-rx.hex",
           "certificates/spi-target.hex", "usb_device/receipt.json"]
    for d in ("spi_modes_delay", "i2c_fast_delay", "usb_device"):
        rel.append(d + "/captures.zip")
        if d != "usb_device":
            rel.append(d + "/result.json")
    for view in VIEWS:
        rel.append(f"can_transceiver/nom_{view}.csv")
        rel.extend(f"census/timing/pxx1/nom_{view}/{f}" for f in ("result.json", "pins.csv"))
    files.extend("results/build7/" + name for name in rel)
    return {f: sha((ROOT / f).read_bytes()) for f in sorted(files)}


def receipt(name):
    base = ROOT / "results/build7"
    row = json.loads((base / name).read_bytes())
    key = next(k for k in ("netlist", "netlist_sha256", "hosted_netlist_sha256") if k in row)
    require(row[key] == NETLIST, f"{name} netlist")
    return row


def archive(path, digest):
    return ZipFile(BytesIO(check_hash(path.read_bytes(), digest)))


def transitions(rows, index, bit, rising):
    return [b[0] for a, b in zip(rows, rows[1:])
            if (a[index] ^ b[index]) & bit and bool(b[index] & bit) == rising]


def pins(raw):
    rows = csv.reader(raw.decode().splitlines())
    next(rows)
    return [(int(r[0]), *(int(v, 16) for v in r[1:5])) for r in rows]


def crc_trace(raw, checked):
    """Measure only changing MISO bits, from falling SCLK to the new level."""
    check_hash(raw, checked["sha256"])
    deltas, seen, prior = [], [], None
    active = False
    for line in raw.decode().splitlines():
        fields = line.split()
        if fields[0] == "B":
            active = fields[2] == "195000"
            prior, falls = None, []
            if active:
                seen.append(int(fields[1]))
        elif active and fields[0] == "E":
            _, case, ps, cs, clk, _, miso, _ = fields
            require(int(case) == seen[-1], "wrong SPI case")
            if prior and cs == "0":
                if prior[0] == "1" and clk == "0":
                    falls.append(int(ps))
                if 8 <= len(falls) < 16 and prior[1] != miso and miso in ("0", "1"):
                    deltas.append(int(ps) - falls[-1])
            prior = clk, miso
    rows = [r for r in checked["rows"] if r["half_ps"] == 195000]
    require([r["id"] for r in rows] == seen and len(seen) == 16 and
            not any(r["errors"] for r in rows), "incomplete SPI sample")
    require(195000 - max(deltas) == min(r["min_setup_ps"] for r in rows), "SPI setup")
    return deltas


def lin_smb(raw):
    # Clean concurrent schedule. First LIN header = break, sync, PID 92.
    # First SMBus Process Call = four writes, repeated START, read address.
    rows = [(int(t), int(host, 16), int(oe, 16)) for t, host, _, oe
            in list(csv.reader(raw.decode().splitlines()))[1:]]
    header = transitions(rows, 1, 32, False)
    replies = transitions(rows, 2, 32, True)
    lin = {0x92: [], 0x61: []}
    # Decode the scheduled PIDs at bit centers, independently of launch time.
    for edge in (header[6], header[15], header[24]):
        pid = 0
        for k in range(8):
            center = edge + (2 * k + 3) * 10**12 // (2 * 19200)
            level = next(host for t, host, _ in reversed(rows) if t <= center)
            pid |= int(bool(level & 32)) << k
        lin[pid].append(next(t for t in replies if t > edge) - edge)
    scl = transitions(rows, 1, 64, False)
    # Select the read-address ACK as the fifth nine-clock group after START.
    ack = scl[1 + 4 * 9 + 1 + 8]  # initial low, four groups, repeated START, eight bits
    releases = [t for t in transitions(rows, 2, 128, False) if t > ack]
    drives = [t for t in transitions(rows, 2, 128, True) if t > ack]
    require(ack < releases[0] < drives[0] < ack + 5000000, "read ACK or first data bit")
    return lin, drives[0] - ack


def sd_trace(raw):
    rows = [[int(x, 16) if i > 4 else int(x) for i, x in enumerate(line.split())]
            for line in raw.decode().splitlines()]
    # The first valid CMD8 follows the initial ignored command and CMD0.
    start = transitions(rows, 1, 1, False)[2]
    falls = [t for t in transitions(rows, 2, 1, False) if t > start]
    first = next(t for t in transitions(rows, 4, 1, False) if t > falls[55])
    require(first < falls[56], "SD R7 first bit")
    return first - falls[55]


def usb_tx_trace(rows):
    falls = transitions(rows, 1, 8, False)
    # D+ starts low. First SYNC after each group of eight input clocks.
    starts = [t for t in transitions(rows, 3, 1, True)]
    require(len(falls) and len(falls) % 8 == 0, "USB data clocks")
    # SDF can briefly pass through SE0 during a two-wire transition.
    # Take only a sustained SE0, excluding sub-100 ns skew transients.
    ends = [a[0] for a, b in zip(rows, rows[1:]) if a[3] & 3 == 0 and b[0] - a[0] > 100000]
    require(len(ends) * 8 == len(falls), "USB packet count")
    return ([next(t for t in starts if t > end) - end for end in falls[7::8]],
            [t - end for t, end in zip(ends, falls[7::8])])


def usb_device_trace(rows):
    go = transitions(rows, 3, 32, True)
    reply = transitions(rows, 4, 1, True)
    require(len(go) == len(reply) == 23, "device launches")
    return [b - a for a, b in zip(go, reply)]


def pxx_trace(rows):
    end = transitions(rows, 1, 4, False)[127]
    first = transitions(rows, 3, 1, False)[0]
    last = transitions(rows, 3, 1, True)[-1]
    return first - end, last - end
