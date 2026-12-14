# SPDX-License-Identifier: Apache-2.0
"""Decode the saved Build 7 pin histories, including handshakes that span frames."""

from bisect import bisect_left, bisect_right
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.append(str(ROOT))
from experiments.build7.ethernet_rx import check, stimulus  # noqa: E402

if not __debug__:
    raise RuntimeError("Verification requires assertions")

# Number of frames before the two recovery probes. All times are in ps.
CASES = {
    "spaced": 16,
    "pair": 2,
    "duplicate": 2,
    "train12": 12,
    "train13": 13,
    "pause13": 13,
    "train16": 16,
    "train32": 32,
}
PERIOD, SPACED, LENGTH = 67_200_000, 880_000_000, 57_600_000


def schedule(case):
    n = CASES[case]
    start = 2_003_000
    edges, frames = [], []
    for i in range(n + 2):
        seed = 101 if case == "duplicate" and i == 1 else (i + 1) * 101
        trial = stimulus.Trial(seed)
        frames.append((start, stimulus.frame(trial)))
        edges.extend((start + t, v) for t, v in stimulus.signal(trial))
        start += PERIOD if case != "spaced" and i + 1 < n else SPACED
        if case == "pause13" and i == 11:
            start += 60_000_000
    edges.append((start, 0))  # Recording stop, one spaced interval after last start.
    return frames, edges


def inspect(case, raw):
    frames, edges = schedule(case)
    reader = csv.reader(raw.decode("ascii").splitlines())
    assert next(reader) == ["ps", "pads", "oe"]
    rows = []
    for time, pads, oe in reader:
        assert oe == "fe"
        rows.append((int(time), int(pads, 16)))
    times = [t for t, p in rows]
    assert rows[0] == (0, 0) and times == sorted(times)
    assert rows[-1][0] == edges[-1][0] + 2 and not rows[-1][1] & 0xC2

    def read(t):
        return rows[bisect_right(times, t) - 1][1]

    def transitions(bit):
        return [
            (t, (p >> bit) & 1)
            for (_, prev), (t, p) in zip(rows, rows[1:])
            if (p ^ prev) & (1 << bit)
        ]

    def pulses(bit):
        changes = transitions(bit)
        assert len(changes) % 2 == 0
        return [(a, b) for (a, _), (b, _) in zip(changes[::2], changes[1::2])]

    assert transitions(0) == edges[:-1]
    assert len(pulses(2)) == 576 * len(frames)
    starts = [start for start, _ in frames]
    for start, packet in frames:
        # Reuse the original decoder for the sampler only. CRC activity can
        # span several frame boundaries and is checked on the full trace.
        lo = bisect_left(times, start)
        hi = bisect_left(times, start + PERIOD)
        spec = dict(start=start, ppm=0, packet=packet.hex())
        check.decode(rows[lo:hi], spec, single=True)
        assert check.ethernet_residue(packet[8:]), "invalid test frame"

    marks = iter(pulses(6))
    accepted, rejected, events = [], [], []
    for (ready, release), (done, clear) in zip(pulses(1), pulses(7), strict=True):
        index = bisect_right(starts, ready) - 1
        start, packet = frames[index]
        assert start + LENGTH < ready < start + LENGTH + 500_000
        assert ready < done < release < clear
        data = bytearray()
        last = ready
        for _ in range(64):
            t, stop = next(marks)
            assert last < t < stop < done and stop - t == 660_000
            data.append(
                sum(((read(t + 60_000 + j * 80_000) >> 5) & 1) << j for j in range(8))
            )
            last = stop
        valid = bool(read(done + 40_000) & 64)
        assert valid == check.ethernet_residue(data), "wrong CRC decision"
        if valid:
            assert next(marks) == (done, clear)
            assert data == packet[8:], "false acceptance"
            accepted.append(index + 1)
        else:
            wrong = [j for j, b in enumerate(data) if b != packet[j + 8]]
            assert index == 0 and wrong == list(range(14, 64, 2))
            if case == "pair":
                assert data[::2] == frames[1][1][8::2]
            rejected.append(
                dict(
                    after_frame=index + 1,
                    crc_input=data.hex(),
                    differing_bytes=len(wrong),
                )
            )
        events.append(
            dict(
                after_frame=index + 1,
                ready_ps=ready,
                done_ps=done,
                release_ps=release,
                crc_ps=done - ready,
            )
        )
    assert next(marks, None) is None, "unaccounted CRC activity"
    return dict(
        frames=len(frames),
        bits_checked=576 * len(frames),
        accepted=accepted,
        rejected=rejected,
        events=events,
        pins_sha256=sha256(raw).hexdigest(),
    )


def verify():
    saved = json.loads((HERE / "results.json").read_text())
    with ZipFile(HERE / "captures.zip") as z:
        assert set(saved["cases"]) == set(CASES)
        for case in CASES:
            result = inspect(case, z.read(case + ".csv"))
            assert result == saved["cases"][case], case
            assert result["pins_sha256"] == saved["gates_sha256"][case], case
            print(
                case,
                "frames",
                result["frames"],
                "accepted",
                result["accepted"],
                "bad CRCs",
                len(result["rejected"]),
            )


if __name__ == "__main__":
    verify()
