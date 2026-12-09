# SPDX-License-Identifier: Apache-2.0
"""Decode peer-end event timestamps, in ps, without simulator state."""
from bisect import bisect_right
import csv
import json
from pathlib import Path

from examples.build6.decode import crc8, require


class Trace:
    def __init__(self, path):
        samples = {}
        with path.open() as stream:
            reader = csv.reader(stream)
            require(next(reader) == ["time_ps", "pads", "oe"], "capture header")
            for t, val, oe in reader:
                pair = int(val, 16), int(oe, 16)
                require(pair[1] in (0x92, 0x9a), "unexpected output ownership")
                require(samples.setdefault(int(t), pair) == pair, "ambiguous event")
        self.times = list(samples)
        require(self.times == sorted(self.times), "event time order")
        self.samples = list(samples.values())
        require(self.times[-1] - self.times[0] == 1211164125, "capture duration")

    def bit(self, pin, t, output=False):
        require(self.times[0] <= t <= self.times[-1], "sample outside capture")
        return (self.samples[bisect_right(self.times, t)-1][int(output)] >> pin) & 1

    def edges(self, pin, output=False):
        return [t for t, a, b in zip(self.times[1:], self.samples, self.samples[1:])
                if (a[int(output)] ^ b[int(output)]) & (1 << pin)]

    def intervals(self, pin, active=1, output=False):
        edges = self.edges(pin, output)
        require(len(edges) % 2 == 0 and self.bit(pin, self.times[0], output) != active,
                "bad idle level or incomplete pulse")
        return list(zip(edges[::2], edges[1::2]))


def hx711(trace, stale):
    edges = trace.intervals(0)
    alarms = trace.intervals(4)
    require(len(alarms) == int(stale), "alarm count")
    require(len(edges) == 178, "clock count")
    words, phases, delays = [], set(), []
    transitions = trace.edges(1)
    for index, count in enumerate([25, 25, 26, 26, 26, 25, 25]):
        frame, edges = edges[:count], edges[count:]
        require(trace.bit(1, frame[0][0]-1) == 0, "sensor not ready")
        word = 0
        for j, (rise, fall) in enumerate(frame):
            phases.add(rise % 25000)
            require(fall-rise == 2500000 and rise-frame[0][0] == j*5001000, "sensor cadence")
            bit = trace.bit(1, rise+100000)
            require(bit == trace.bit(1, fall-1), f"100 ns deadline at {index+1}/{j+1}")
            changes = [t-rise for t in transitions if rise <= t < fall]
            require(len(changes) <= 1 and all(d <= 100000 for d in changes), "sensor glitch or late reply")
            delays.extend(changes)
            if j < 24:
                word = 2*word + bit
            else:
                require(bit == 1, "sensor tail")
        expected = 0x61c387 if index in (3, 4, 5) else 0x923456
        if stale and index == 3:
            expected = 0x923456
            on, off = alarms[0]
            require(frame[23][1] <= on < frame[24][0] and frame[24][1] <= off < frame[25][0],
                    "alarm on wrong conversion")
        require(word == expected, f"sensor frame {index+1}")
        words.append(f"{word:06x}")
    require(len(phases) == 25, "incomplete core phase sweep")
    return words, alarms, max(delays), len(phases)


def spi(trace, requests):
    selects, clocks = trace.intervals(6, 0), trace.intervals(5)
    windows = trace.intervals(3, output=True)
    require(len(selects) == len(windows) == len(requests) == 14 and len(clocks) == 224, "SPI length")
    replies, reply_times = [], []
    for index, ((start, end), (drive, release)) in enumerate(zip(selects, windows)):
        require(start < drive < start+500000 and end < release <= end+250000, "MISO ownership")
        incoming = outgoing = 0
        for j, (rise, fall) in enumerate(clocks[index*16:][:16]):
            require(fall-rise == 501000 and rise-start == 500000+1001000*(j+(j>=8)), "SPI clock")
            if j < 8:
                incoming = 2*incoming + trace.bit(2, rise)
            else:
                require(len({trace.bit(3, rise+d) for d in (-5000, 0, 5000)}) == 1, "SPI aperture")
                outgoing = 2*outgoing + trace.bit(3, rise)
                reply_times.append(rise)
        require(incoming == requests[index] and outgoing == crc8(incoming), "SPI data or CRC")
        replies.append(outgoing)
    return replies, reply_times


def uart(trace, period):
    # Recover each start independently, then sample only at receiver mid-bits.
    edges = trace.edges(7)
    require(trace.bit(7, trace.times[0]) == trace.bit(7, trace.times[-1]) == 1, "TX idle")
    frames, next_start = [], 0
    for t in edges:
        if t < next_start or trace.bit(7, t):
            continue
        bits = [trace.bit(7, t + period//2 + i*period) for i in range(10)]
        require(bits[0] == 0 and bits[9] == 1, "UART framing")
        frames.append((t, sum(b << i for i, b in enumerate(bits[1:9]))))
        next_start = t + 19*period//2
    require(len(frames) == 28, "UART frame count")
    return frames


def check(folder):
    results = {}
    for name in ("healthy", "stale", "wrong-address"):
        trace = Trace(folder / name / "events.csv")
        requests = bytes.fromhex((folder / name / "requests.hex").read_text())
        words, alarms, maximum, phases = hx711(trace, name == "stale")
        replies, times = spi(trace, requests)
        frames = uart(trace, 1000000)
        for period in (980000, 1020000):
            require(uart(trace, period) == frames, "UART changed with receiver clock")
        mismatches = [i+1 for i, (x, y) in enumerate(zip(requests, replies))
                      if (frames[2*i][1], frames[2*i+1][1]) != (x, y)]
        if name == "wrong-address":
            require(len(mismatches) == 13 and not any(v for _, v in frames), "wrong mailbox control")
        else:
            require(not mismatches, "UART mailbox contents")
        overlaps = [t for t in times if any(a <= t < b for a, b in alarms)
                    and any(start <= t < start+10000000 for start, _ in frames)]
        if name == "stale":
            require(overlaps, "no concurrent SPI, UART and alarm")
        results[name] = dict(sensor_words=words, phases=phases, alarms_ps=alarms,
                             max_sensor_transition_ns=maximum/1000, overlap_samples=len(overlaps),
                             requests=requests.hex(), replies=bytes(replies).hex(),
                             uart=bytes(v for _, v in frames).hex(), mismatches=mismatches,
                             receiver_bit_period_ns=[980, 1000, 1020])
    return results


if __name__ == "__main__":
    import sys
    print(json.dumps(check(Path(sys.argv[1])), indent=2))
