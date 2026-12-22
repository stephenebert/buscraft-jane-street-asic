#!/usr/bin/env python3
"""Independent diagnostic census from the raw reader files. All times are ps."""
from bisect import bisect_left
from pathlib import Path

PHASES = list(range(200, 17000, 200)) + list(range(17000, 20000, 10))
RETURN = 22000


def records(path, counted=False):
    with path.open() as stream:
        count = int(next(stream)) if counted else None
        rows = [(int(t), int(a, 16), int(b, 16))
                for t, a, b in map(str.split, stream)]
    if count is not None and count != len(rows):
        raise ValueError(f"{path}: bad row count")
    if any(x[0] > y[0] for x, y in zip(rows, rows[1:])):
        raise ValueError(f"{path}: timestamps out of order")
    return rows


def measure(inputs, edges, lane):
    clock = 1 << (2 * lane)
    data = clock << 1
    # During replay the host drives the clock and releases the data wire.
    pulses = []
    high = False
    for t, host, mask in inputs:
        active = bool(host & mask & clock)
        if active != high and not (mask & data):
            pulses.append((t, active))
        high = active
    if len(pulses) != 64 * 25 * 2 or any(
            level != (i % 2 == 0) for i, (_, level) in enumerate(pulses)):
        raise ValueError("expected 64 frames of 25 clock pulses")

    # Collapse writes on other lanes. Keep high impedance distinct from low.
    changes = []
    for t, oe, po in edges:
        level = int(bool(po & data)) if oe & data else -1
        if not changes or changes[-1][1] != level:
            changes.append((t, level))
    times = [t for t, _ in changes]
    samples = {"rise": [], "fall": []}
    for i in range(32 * 25, 64 * 25):
        start, end = pulses[2*i][0], pulses[2*i+1][0]
        bit = i % 25
        expected = 1 - bit % 2  # 0xaaaaaa, MSB first, then busy high
        left = bisect_left(times, start)
        right = bisect_left(times, end)
        if (left == 0 or right != left + 1 or
                changes[left-1][1] != 1 - expected or changes[left][1] != expected):
            raise ValueError(f"unexpected DOUT at frame {i//25+1}, pulse {bit+1}")
        if bit < 24:
            delay = times[left] + RETURN - start
            samples["rise" if expected else "fall"].append((start % 20000, delay))
    return samples


def summarize(direction, samples):
    samples.sort()
    if len(samples) != 384 or [p for p, _ in samples] != PHASES:
        raise ValueError(f"{direction}: incomplete or repeated phases")
    late = [p for p, d in samples if d > 100000]
    span = f"{late[0]}..{late[-1]}" if late else "-"
    jumps = [f"{p}->{q} ({d}->{e})" for (p, d), (q, e)
             in zip(samples, samples[1:]) if abs(e-d) > 10000]
    print(f"  {direction}  worst {max(d for _, d in samples):6d}"
          f"  late {len(late):3d}/384  phases {span:12s}"
          f"  jumps {', '.join(jumps) or '-'}")


def main():
    print("ps from host clock rise, including 22000 ps return. Late >100000.")
    print("Late phases show min..max. Jumps >10000 show phase (delay).")
    for name in ("slow-1023", "slow-0213", "slow-0123", "slow-0321"):
        folder = Path("runs") / name
        inputs = records(folder / "input.txt", counted=True)
        edges = records(folder / "edges.txt")
        for lane in range(4):
            print(f"{name} lane {lane}")
            for direction, samples in measure(inputs, edges, lane).items():
                summarize(direction, samples)


if __name__ == "__main__":
    main()
