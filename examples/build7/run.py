# SPDX-License-Identifier: Apache-2.0
"""Build the one-engine Modbus demonstration and capture independent UART pins."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from examples.build7.modbus import BAUD, image
from examples.build7.decode import verify
from tools.hardware_profile import WIDE, profile
from tools.sram_simulation import sram_models

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BIT = round(10**12 / BAUD)  # Peer clock is independent of chip clock.


def request(low):
    body = bytes((0x11, 3, 1, low, 0, 1))
    crc = 0xFFFF
    for octet in body:
        crc ^= octet
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return body + crc.to_bytes(2, "little")


def bad_crc(frame):
    return frame[:-1] + bytes([frame[-1] ^ 1])


def host(out, counter_only):
    a, b, unsupported, counter = map(request, (0x20, 0x21, 0x22, 0x23))
    trials = (
        ("read-a", a, 0, BIT),
        ("bad-crc", bad_crc(a), 0, BIT),
        ("retry-a", a, 0, BIT),
        ("bad-address", unsupported, 0, BIT),
        ("retry-b", b, 0, BIT),
        ("missing-trailer", b[:-2], 0, BIT),
        ("retry-short", a, 0, BIT),
        ("extra-zero", a + b"\0", 0, BIT),
        ("retry-long", b, 0, BIT),
        ("old-gap", a, 4_750_000, 2_083 * 25_000),
        ("excess-gap", a, 22 * BIT, BIT),
        ("retry-gap", a, 0, BIT),
        ("counter-ff", counter, 0, BIT),
        ("bad-counter-crc", bad_crc(counter), 0, BIT),
        ("counter-carry", counter, 0, BIT),
        ("counter-next", counter, 0, BIT),
        ("old-fast", a, 0, 2_066 * 25_000),
        ("old-slow", a, 0, 2_086 * 25_000),
    )
    if counter_only:
        trials = trials[12:15]  # Counter, bad CRC, carry on the immediate retry.
    timeline, changes = [], []
    time, last = 44 * BIT + 7_003, 1
    for name, payload, gap, period in trials:
        start = time
        for index, byte in enumerate(payload):
            if index == 6:
                time += gap
            for bit in [0, *[(byte >> n) & 1 for n in range(8)], 1, 1]:
                if bit != last:
                    changes.append((time, bit))
                    last = bit
                time += period
        timeline.append(dict(name=name, start_ps=start, end_ps=time,
                             request=payload.hex(), gap_ps=gap, period_ps=period))
        # A rejected frame gets exactly four nominal characters of silence.
        rejected = name in ("bad-crc", "bad-address", "missing-trailer",
                            "extra-zero", "excess-gap", "bad-counter-crc")
        time += (44 if rejected else 171) * BIT
    changes.append((time, 1))
    (out / "host.txt").write_text("".join(f"{t} {b}\n" for t, b in changes))
    (out / "windows.json").write_text(json.dumps(timeline, indent=2) + "\n")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--mhz", required=True, type=int, choices=(40, 50))
    parser.add_argument("--netlist", type=Path)
    parser.add_argument("--cells", type=Path)
    parser.add_argument("--counter-only", action="store_true",
                        help="three-request carry and recovery check (same program)")
    args = parser.parse_args()
    if bool(args.cells) != bool(args.netlist):
        parser.error("specify --netlist and --cells together")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    words = image(args.mhz * 10**6).words
    (out / "image.hex").write_text("".join(f"{w:04x}\n" for w in words))
    host(out, args.counter_only)
    fixture = ROOT / "experiments/hx711_timing"
    if args.netlist:
        logic = [args.cells / f for f in ("sg13cmos5l_udp.v", "sg13cmos5l_stdcell.v")]
        logic.append(args.netlist)
    else:
        logic = [ROOT / path for path in profile(WIDE)["rtl_sources"]]
    sources = sram_models(ROOT) + logic + [HERE / "modbus_tb.sv"]
    source_hashes = {p.name: digest(p) for p in sources + [fixture / "loader_tasks.vh",
                     HERE / "modbus.py", HERE / "run.py", HERE / "decode.py",
                     ROOT / "tools/protocol_program.py", ROOT / "tools/hardware_profile.py"]}
    subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-s", "modbus_tb",
                    "-I", fixture, "-o", out / "modbus.vvp", *sources], check=True)
    with (out / "simulation.log").open("w") as log:
        rc = subprocess.run(["vvp", "modbus.vvp", f"+HALF_PS={500_000 // args.mhz}",
                             f"+SIZE={len(words)}"], cwd=out,
                            stdout=log, stderr=subprocess.STDOUT).returncode
    if rc:
        raise RuntimeError((out / "simulation.log").read_text()[-1500:])
    summary = verify(out, counter_only=args.counter_only)
    summary.update(clock_mhz=args.mhz, instruction_words=len(words),
                   model="functional gates" if args.netlist else "RTL",
                   sources=source_hashes, recorded={f: digest(out / f) for f in
                   ("windows.json", "host.txt", "image.hex", "pins.csv", "simulation.log")})
    (out / "verified.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(args.mhz, "MHz", len(words), "words", summary["replies"], "replies",
          summary["rejections"], "quiet controls")


if __name__ == "__main__":
    main()
