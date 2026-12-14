# SPDX-License-Identifier: Apache-2.0
"""Predict public SD MISO and output-enable edges before opening the RTL capture."""

from bisect import bisect_right
from collections import Counter
from hashlib import sha256
from pathlib import Path
import argparse
import json
import sys

CLOCK, WIRE = 20_000, 10_000  # ps


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def stimulus(requests, half):
    # (time, CS:SCK:1:MOSI) at the host. 1 is the undriven MISO pull-up.
    host = [(0, 11)]
    frames = []
    t = 0
    for payload in requests:
        t += 4 * half
        samples = []
        for byte in payload:
            for k in reversed(range(8)):
                mo = (byte >> k) & 1
                host.extend([(t, 2 | mo), (t + half, 6 | mo)])
                samples.append(t + half)
                t += 2 * half
        frames.append(samples)
        host.extend([(t, 2 | mo), (t + half, 11)])
        t += 2 * half
        for _ in range(8):
            host.extend([(t + half, 15), (t + 2 * half, 11)])
            t += 2 * half
    check(frames, "empty stimulus")
    return host, frames, t


def predict(engines, source, phase, end):
    memory, counts = [0] * 512, Counter()
    # Each loader frame consumes five edges. Each command takes three frames.
    # Two configure tasks (9 commands + 4 selectors each), two bank selects,
    # four uploads (3 setup commands then 2 per word), four START commands.
    frames = 2 * 31 + 2 + 3 * (4 * 3 + 2 * sum(len(e.image) for e in engines) + 4)
    cursor = 525 - 2 + frames * 5 + 32  # two edges qualify reset
    # STARTs 3, 2, bank switch, 1, 0. Execute on the edge following START.
    first = (-32, -47, -67, -82)  # counts relative to capture, engines 0 through 3
    a, b, c, d = engines
    meta = sync = 27  # stable MOSI, CS, MISO and feedback high, SCK low
    result = [(0, 1, 0)]
    h = 0
    tick = min(first)
    while (t := tick * CLOCK + CLOCK // 2 - phase) < end:
        while h + 1 < len(source) and source[h + 1][0] + WIRE <= t:
            h += 1
        # An output launched at the previous edge reaches the input after
        # 10 ns, before this edge. Only E0 drives MISO and E3 drives pad 4.
        inputs = source[h][1] & (a.pins | ~a.oe)
        inputs |= ((d.pins | ~d.oe) & 1) << 4
        owner = (cursor + tick) % 4
        for k, engine in enumerate(engines):
            if tick >= first[k]:
                pins = sync & 15 if k != 3 else (sync & 14) | (sync >> 4)
                engine.step(pins, owner == k, memory, counts)
        sync, meta = meta, inputs
        if a.oe not in (0, 2) or b.oe or c.oe or d.oe != int(tick > first[3]):
            raise ValueError(f"unexpected driver at {tick}")
        state = ((a.pins | ~a.oe) >> 1 & 1, a.oe >> 1)
        if t + WIRE < end and state != result[-1][1:]:
            result.append((t + WIRE, *state))
        tick += 1
    check(
        all(e.running and not e.paused and not e.fault for e in engines),
        "engine status",
    )
    return result, tick - min(first), counts


def normalize(rows):
    out = []
    for t, value in rows:
        if not out or out[-1][1] != value:
            out.append((t, value))
    return out


def compare(trace, source, prediction, frames):
    # Take the settled value of simultaneous delta-cycle changes.
    actual = {}
    last = -1
    for line in trace.splitlines():
        time, value = line.split()
        t = int(time)
        check(t >= last and len(value) == 5 and not set(value) - set("01"), line)
        actual[t] = int(value, 2)
        last = t
    # The last idle falling edge coincides with capture ending.
    check(
        normalize((t, v >> 2) for t, v in actual.items())
        == normalize((t, (h >> 2) * 2 + (h & 1)) for t, h in source[:-1]),
        "host",
    )
    seen = [
        (t, v >> 1, v & 1) for t, v in normalize((t, v & 3) for t, v in actual.items())
    ]
    for row, (p, s) in enumerate(zip(prediction, seen)):
        if p != s:
            raise ValueError(f"edge {row} predicted {p}, observed {s}")
    check(len(seen) == len(prediction), f"events {len(seen)} vs {len(prediction)}")

    def sample(signal, t):
        return signal[bisect_right(signal, (t, 2, 2)) - 1][1:]

    reply = []
    for frame in frames:
        bits = [sample(prediction, t) for t in frame]
        check(bits == [sample(seen, t) for t in frame], "MISO sample")
        reply.append(
            bytes(
                int("".join(str(b) for b, _ in bits[i : i + 8]), 2)
                for i in range(0, len(bits), 8)
            )
        )
    return reply


def forecast(folder, repo):
    sys.path.insert(0, str(repo / "test/build7_reference"))
    from model import Engine

    header, *rows = (folder / "host.txt").read_text().splitlines()
    *sizes, half, phase = map(int, header.split())
    check(len(sizes) == 4 and 0 <= phase < CLOCK and half > CLOCK, "host header")
    engines = []
    for i, n in enumerate(sizes):
        image = [int(s, 16) for s in (folder / f"e{i}.hex").read_text().split()]
        check(
            len(image) == n and 0 < n <= 512 and all(0 <= w <= 65535 for w in image),
            "image",
        )
        engines.append(Engine(dict(enumerate(image))))
    requests = []
    for row in rows:
        length, hex_payload = row.split(maxsplit=1)
        requests.append(bytes.fromhex(hex_payload))
        check(len(requests[-1]) == int(length), "frame length")
    source, frames, end = stimulus(requests, half)
    prediction, edges, counts = predict(engines, source, phase, end)
    return requests, source, frames, prediction, edges, counts


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--folder", type=Path, required=True, help="one RTL run from run.py"
    )
    cli.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[2],
        help="repository root if running a copy of this script elsewhere",
    )
    args = cli.parse_args()
    requests, source, frames, prediction, edges, counts = forecast(
        args.folder, args.repo
    )
    digest = sha256(json.dumps(prediction, separators=(",", ":")).encode()).hexdigest()
    print(f"Predicted {len(prediction) - 1} changes, SHA-256 {digest}", flush=True)
    reply = compare((args.folder / "trace.txt").read_text(), source, prediction, frames)
    print(
        f"PASS {sum(map(len, frames)):,} selected MISO and enable samples, "
        f"{len(prediction) - 1:,} changes at the predicted times"
    )
    print(
        f"core edges from E3 entry {edges}, shared loads {counts['loads']}, stores {counts['stores']}"
    )
    for tx, rx in zip(requests, reply):
        print(
            f"CMD{tx[0] & 63} LBA{int.from_bytes(tx[1:5], 'big')}, {len(tx) * 8} samples, "
            f"head {rx[6:10].hex()}, tail {rx[-4:].hex()}"
        )
        if tx[0] == 0x51 and len(rx) == 524:
            print("sector SHA-256", sha256(rx[10:-2]).hexdigest())


if __name__ == "__main__":
    main()
