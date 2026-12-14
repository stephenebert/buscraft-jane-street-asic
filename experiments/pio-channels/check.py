# SPDX-License-Identifier: Apache-2.0
"""Replay two RP2040 PIO programs using a shared GPIO timeline."""
from bisect import bisect_right
from collections import deque
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from pioemu import State, __version__, emulate

HERE = Path(__file__).resolve().parent
TICK, WIRE, US = 8_000, 10_000, 1_000_000  # picoseconds
A, B = 0x923456, 0x61C387
SCHEDULE = "0f34be53d274523c5d24b2c9b429e884a58c85496cd3426ca6634bfe0859d48b"


def require(ok, why):
    if not ok:
        raise ValueError(why)


def recorded():
    with ZipFile(HERE.parent / "matched-reader/captures.zip") as archive:
        data = archive.read("schedule.txt")
    require(sha256(data).hexdigest() == SCHEDULE, "unexpected reader schedule")
    edges = [tuple(map(int, line.split())) for line in data.splitlines()]
    frames = []
    for count in (25, 25, 26, 26, 26, 25, 25):
        frames.append(edges[:2 * count])
        del edges[:2 * count]
    require(not edges and len(frames[-1]) == 50, "reader pulse count")
    return frames


def synthetic(counts, gap=200_000):
    # 200 ns clock halves, optional extra low time before pulse 26.
    frames = []
    for i, count in enumerate(counts):
        edges = []
        t = (1 + 24 * i) * US
        for j in range(count):
            edges.extend([(t, 1, WIRE), (t + 200_000, 0, WIRE)])
            t += 200_000 + (gap if j == 24 else 200_000)
        frames.append(edges)
    return frames


def level(trace, when):
    return trace[bisect_right(trace, (when, 1)) - 1][1]


def machine(name, clock, end, data=None, stale=False):
    program = [int(s, 16) for s in (HERE / f"{name}.hex").read_text().splitlines()]
    require(0 < len(program) <= 32, name)
    if data is None:
        fifo = [A << 8, B << 8] + ([A << 8] if stale else [])
        pin, initial = 0, 1
    else:
        # Low five bits point to restore_a and select_next in checker.pio.
        fifo = [A << 8 | 18, B << 8 | 21]
        pin, initial = 2, 0
    start = State(pin_directions=1 << pin, pin_values=initial << pin,
                  transmit_fifo=deque(fifo))

    def inputs(cycle: int):
        t = (cycle - 3) * TICK  # three input stages on both pins
        return level(clock, t) << 1 | (level(data, t) if data else 0)

    states = emulate(program, initial_state=start, jmp_pin=1, input_source=inputs,
                     stop_when=lambda op, s: s.clock * TICK >= end,
                     out_base=pin, out_count=1, set_base=pin, set_count=1,
                     shift_osr_right=False, shift_isr_right=False)
    trace = [(-3 * TICK, initial)]
    for before, after in states:
        if (before.pin_values ^ after.pin_values) & (1 << pin):
            trace.append(((before.clock + 1) * TICK, (after.pin_values >> pin) & 1))
    require(after.clock * TICK >= end and not after.transmit_fifo, name + " incomplete")
    return trace


def flip_bits(frames, data):
    # Alter only the signal seen by the checker from 100 ns into one pulse
    # to 100 ns into the next. Frames 1 and 50 are healthy.
    mask = [(-3 * TICK, 0)]
    for j, frame in enumerate(frames[1:-1]):
        index = 2 * (j // 2)
        mask.extend([(frame[index][0] + 100_000, 1), (frame[index + 2][0] + 100_000, 0)])
    return [(t, level(data, t) ^ level(mask, t)) for t, _ in sorted(data + mask)]


def replay(frames, *, stale=False, flips=False, timeout=False):
    # The two state machines receive only pin levels. No frame markers,
    # host decisions, FIFO refills, or feedback from the alarm to the sensor.
    clock = [(-3 * TICK, 0)] + [(t + d, v) for f in frames for t, v, d in f]
    end = clock[-1][0] + 8 * US
    data = machine("sensor", clock, end, stale=stale)
    observed = flip_bits(frames, data) if flips else data
    alarm = machine("checker", clock, end, observed)

    # Independently score the reader's two samples on every pulse.
    words, changes, alarms = [], [], []
    selected, injected = A, False
    for i, frame in enumerate(frames, 1):
        expected = selected
        if stale and not injected and selected == B:
            expected, injected = A, True
        lost = timeout and i == 2
        if lost:
            expected = ((A << 1) | 1) & 0xFFFFFF  # pulse 26 consumed the MSB
        busy = level(data, frame[0][0] - 100_000 - WIRE)
        require(busy == int(lost), f"frame {i} ready")
        sample = 0
        for j, ((rise, high, delay), (fall, low, _)) in enumerate(zip(frame[::2], frame[1::2])):
            bit = (expected >> (23 - j)) & 1 if j < 24 else 1
            early = level(data, rise + 100_000 - WIRE)
            late = level(data, fall - 1 - WIRE)
            require(high == 1 and low == 0 and early == late == bit, f"frame {i}, pulse {j+1}")
            if j < 24:
                sample = (sample << 1) | early
                if early != level(data, rise - WIRE):
                    edge = data[bisect_right(data, (rise - WIRE, 1))][0]
                    require(edge > rise + delay, "premature data")
                    changes.append(edge + WIRE - rise)
        words.append(f"{sample:06X}")
        if (not lost and sample != selected) or (flips and 1 < i < len(frames)):
            alarms.append(i)
        selected = B if len(frame) == 52 else A

    require(len(alarm) == 1 + 2 * len(alarms), "alarm edge count")
    for i, (on, high), (off, low) in zip(alarms, alarm[1::2], alarm[2::2]):
        f = frames[i - 1]
        require(high == 1 and low == 0 and f[47][0] < on < f[48][0] and
                f[49][0] < off < f[49][0] + 200_000, "alarm timing")
    digest = sha256(json.dumps([data, observed, alarm], separators=(",", ":")).encode())
    result = dict(pulses=sum(map(len, frames)) // 2, pins_sha256=digest.hexdigest())
    if flips:
        result.update(single_bit_alarms=len(alarms), healthy_frames=[1, len(frames)])
    else:
        result.update(words=words, alarm_frames=alarms)
    if timeout:
        result.update(missing_ready_frame=2, requested=f"{B:06X}")
    else:
        result.update(changing_bits=len(changes), latest_data_ps=max(changes))
    return result


def run():
    require(__version__ == "0.88.0", "use rp2040-pio-emulator 0.88.0")
    return dict(
        emulator=__version__,
        schedule_sha256=SCHEDULE,
        healthy=replay(recorded()),
        stale=replay(recorded(), stale=True),
        reordered=replay(synthetic([26, 25, 26, 26, 25]), stale=True),
        bit_flips=replay(synthetic([26, 25] * 25), flips=True),
        gap_4us=replay(synthetic([26, 25], gap=4 * US)),
        gap_5us=replay(synthetic([26, 25], gap=5 * US), timeout=True),
    )


if __name__ == "__main__":
    require(run() == json.loads((HERE / "results.json").read_bytes()), "changed result")
    print("PASS 178 pulses per run. Healthy quiet, stale alarm on frame 4, reordered on frame 2.")
    print("PASS 48 single-bit alarms. At 4 us B arrived correctly.")
    print("Expected failure at 5 us: missing ready, shifted 2468AD, no alarm.")
