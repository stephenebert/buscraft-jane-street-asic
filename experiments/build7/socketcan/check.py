# SPDX-License-Identifier: Apache-2.0
"""Grade both transmitters, the digital bus and Linux separately. No HDL tools required."""

import argparse
from bisect import bisect_right
from hashlib import sha256
import json
from pathlib import Path

from ..can_arbitration.check import BIT, LOCAL, decode, require
from ..can_transceiver.check import read, DELAY
from .trial import HERE, RESULTS, messages


def schedule():
    """One outstanding reply. A loss cannot replace the pending snapshot."""
    writes = messages()
    yield "seed", *writes[0], None
    yield "corrupt", *writes[1], None
    pending = writes[0][1] ^ 0xA5
    for ident, value in writes[2:]:
        if ident < LOCAL:
            yield "race", ident, value, ident
            yield "node_retry", LOCAL, pending, None
        else:
            yield "race", LOCAL, pending, ident
            yield "adapter_retry", ident, value, None
        pending = value ^ 0xA5
    yield "adapter_crc", LOCAL, pending, None
    yield "node_retry", LOCAL, pending, None


def grade(rows):
    times, starts, requests, feedback, observed = [], [], [], [], []
    req = rx = bus = 1
    idle = 0
    for t, request, peer, node, level, enable in rows:
        require(enable == 0x7E and {request, peer, node, level} <= {0, 1}, "drive mask or level")
        require(not times or t >= times[-1], "event order")
        times.append(t)
        if req and not request:
            requests.append(t)
        req = request
        if bus != (peer & node):
            bus = peer & node
            feedback.append((t + DELAY, bus))
        if rx != level:
            observed.append((t, level))
            rx = level
            if level:
                idle = t
            elif t - idle >= 10 * BIT:
                starts.append(t - DELAY)
    specs = list(schedule())
    require(times[0] == 0 and req == rx == bus == 1 and feedback == observed, "RXD feedback")
    require(len(starts) == len(specs) and len(requests) == 11, "starts or requests")
    frames = []
    offsets = []
    for i, (start, (kind, target, data, challenger)) in enumerate(zip(starts, specs)):
        end = starts[i + 1] if i + 1 < len(starts) else times[-1]
        if kind in ("race", "adapter_crc"):
            require(requests and 0 < start - requests.pop(0) < BIT // 8, "request timing")
        samples = [rows[bisect_right(times, start + BIT * j + BIT // 2) - 1] for j in range(60)]
        peer, tx, rx = ([r[k] for r in samples] for k in (2, 3, 4))
        n, address, value, crc, rem, stuff = decode(rx)
        require((address, value) == (target, data), "unexpected payload, ID or retry")
        require(rem == int(kind == "corrupt"), "wire CRC")
        require(end - start >= (n + 13) * BIT and rx[n] and all(rx[n + 2 : n + 13]), "trailer")
        slot = n + 1
        owner = address == LOCAL
        ack = kind not in ("corrupt", "adapter_crc")
        require(
            tx[slot] == int(owner or not ack) and peer[slot] == int(not owner or not ack),
            "ACK owner",
        )
        diff = None
        if challenger is not None:
            diff = 12 - (LOCAL ^ challenger).bit_length()
            for drive, ident in [(tx, LOCAL), (peer, challenger)]:
                prefix = [0] + [int(c) for c in f"{ident:011b}"]
                require(drive[: diff + 1] == prefix[: diff + 1], "contending identifier")
        # Check intermediate drive changes too. Dominance can hide an illegal pulse.
        previous = (1, 1)
        ack_edges = []
        boundaries = set()
        for t, _, p, x, _, _ in rows[bisect_right(times, start) - 1 : bisect_right(times, end - 1)]:
            delta = t - start
            receiver = int(not owner)
            for index, level in enumerate((p, x)):
                if previous[index] == level:
                    continue
                if slot * BIT <= delta <= (slot + 1) * BIT and index == receiver:
                    ack_edges.append((delta - slot * BIT, level))
                else:
                    boundary = round(delta / BIT)
                    require((index, boundary) not in boundaries, "multiple changes at data edge")
                    boundaries.add((index, boundary))
                    offsets.append(abs(delta - boundary * BIT))
                    require(offsets[-1] <= 50_000, "off-boundary data edge")
            previous = (p, x)
            if diff is not None and delta < diff * BIT + BIT // 4:
                continue
            in_ack = slot * BIT <= delta < (slot + 1) * BIT
            if in_ack:
                require((x if owner else p) == 1, "transmitter drove its own ACK")
            if not (in_ack and ack):
                require((p if owner else x) == 1, "loser or receiver drove outside ACK")
            if delta >= n * BIT + BIT // 4 and not in_ack:
                require(p and x, "dominant trailer")
        require([level for _, level in ack_edges] == ([0, 1] if ack else []), "ACK shape")
        frames.append(
            dict(
                kind=kind,
                id=f"{address:03X}",
                data=f"{value:02X}",
                crc=f"{crc:04X}",
                stuff=stuff,
                ack=("adapter" if owner else "node") if ack else None,
                divergence=diff,
                start_ps=start,
            )
        )
    require(not requests, "extra stimulus")
    return dict(
        frames=frames,
        feedback_edges=len(observed),
        rows=len(rows),
        data_edges=len(offsets),
        max_boundary_offset_ps=max(offsets),
    )


def reject_changes(rows, report):
    frames = report["frames"]
    start = frames[2]["start_ps"]
    times = [r[0] for r in rows]
    # The peer leads with ID 155. Drive a hidden low on the losing TXD.
    hidden = rows.copy()
    for j, bit in ((1, 0), (3, 1)):
        t = start + 2 * BIT + j * BIT // 4
        i = bisect_right([x[0] for x in hidden], t)
        _, r, p, x, y, e = hidden[i - 1]
        require(p == 0 and y == 0, "control must be masked")
        hidden.insert(i, (t, r, p, bit, y, e))
    ack = frames[0]["start_ps"] + (43 + len(frames[0]["stuff"])) * BIT
    no_ack = [
        (t, r, p, 1, 1, e) if ack <= t < ack + BIT + DELAY else (t, r, p, x, y, e)
        for t, r, p, x, y, e in rows
    ]
    skew = rows.copy()
    i = next(i for i, row in enumerate(rows) if not row[4])
    skew[i] = (times[i] + 1, *rows[i][1:])
    missing_request = [(t, 1 if t < start else r, p, x, y, e) for t, r, p, x, y, e in rows]

    def self_ack(f):
        field = 3 if f["id"] == "555" else 2
        slot = f["start_ps"] + (43 + len(f["stuff"])) * BIT
        altered = rows.copy()
        for offset, level in [(BIT // 4, 0), (3 * BIT // 8, 1)]:
            t = slot + offset
            event = list(rows[bisect_right(times, t) - 1])
            require(event[5 - field] == 0 and event[4] == 0, "unmasked control")
            event[0], event[field] = t, level
            altered.insert(bisect_right([r[0] for r in altered], t), tuple(event))
        return altered

    for change in (skew, no_ack, hidden, missing_request, self_ack(frames[0]), self_ack(frames[3])):
        try:
            grade(change)
        except ValueError:
            continue
        raise ValueError("accepted altered pins")
    return 6


def check_session(root, mode, pins):
    info = json.loads((root / mode / "session.json").read_text())
    require(info["model"] == mode and info["guest"] == (mode != "slow"), "live guest or replay")
    require(info["skipped_timing_checks"] == (3044 if mode == "slow" else 0), "timing checks")
    frames = pins["frames"]
    requests = [f"t{i:03X}1{b:02X}\r" for i, b in messages()]
    replies = [f"t5551{f['data']}\r" for f in frames if f["ack"] == "adapter"]
    require(len(replies) == 11 and len(info["steps"]) == 13, "guest frame count")
    adapter_log = []
    for i, step in enumerate(info["steps"]):
        adapter_log.append("READY")
        require(step["send"] == (requests[i] if i < 12 else None), "serial input")
        expected = [replies[i - 2]] if i >= 2 else []
        require(step["receive"] == expected, "serial return")
        adapter = [[int(line[5:7], 16), 0] for line in expected]
        if i == 12:
            adapter.insert(0, [adapter[0][0], 0x4599])
        require(step["adapter"] == adapter, "adapter CRC and drop")
        adapter_log.extend(f"ADAPTER {byte:02x} {rem:04x}" for byte, rem in adapter)
        adapter_log.append("DONE")
    adapter_log.append("PASS engines active")
    log = (root / mode / "adapter.txt").read_text().splitlines()
    require(log[:-1] == adapter_log and log[-1].endswith("(1ps)"), "adapter log and end status")
    if mode != "slow":
        from .guest.check import check

        g = root / mode / "guest"
        from .guest.controls import controls

        require(
            check(g) == dict(tx=12, rx=11, quiet=13) and len(controls(g)) == 6, "guest controls"
        )
        stream = json.loads((g / "stream.json").read_text())
        for event, wanted in [("tx", requests), ("rx", replies)]:
            require(
                [e["serial"] for e in stream if e["event"] == event] == wanted, "Linux " + event
            )
    return replies


def inspect(root):
    result = {}
    for mode in ("rtl", "gates", "slow"):
        path = root / mode / "events.csv"
        rows = read(path)
        report = grade(rows)
        report["rejected_edits"] = reject_changes(rows, report)
        report["replies"] = check_session(root, mode, report)
        report["pins_sha256"] = sha256(path.read_bytes()).hexdigest()
        result[mode] = report
        print(mode, len(report["frames"]), "frames, 10 contests, 6 pin controls")
    require(result["rtl"] == result["gates"], "RTL/gates differed")
    for mode in ("gates", "slow"):
        require((root / mode / "session.json").exists(), "session")
        require(
            json.loads((root / mode / "session.json").read_text())["steps"]
            == json.loads((root / "rtl/session.json").read_text())["steps"],
            "serial transcript",
        )

    def semantic(mode):
        return [
            {k: v for k, v in frame.items() if k != "start_ps"} for frame in result[mode]["frames"]
        ]

    require(semantic("rtl") == semantic("slow"), "delay replay differed")
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path, nargs="?", default=RESULTS)
    root = cli.parse_args().root
    record = json.loads((root / "receipt.json").read_text())
    for name, hash_ in record["files"].items():
        require(sha256((root / name).read_bytes()).hexdigest() == hash_, name)
    for name, hash_ in record["sources"].items():
        require(sha256((HERE / name).read_bytes()).hexdigest() == hash_, name)
    lock = json.loads((HERE / "lock.json").read_text())
    require(
        sha256((HERE / "PLAN.md").read_bytes()).hexdigest() == lock["contract_sha256"],
        "contract hash",
    )
    for name, expected in record["fixture"].items():
        require(sha256((root / "fixture" / name).read_bytes()).hexdigest() == expected, name)
    setup = (root / "fixture" / "setup.vh").read_text().splitlines()
    for engine, image in enumerate(lock["images"]):
        words = (root / "fixture" / f"engine{engine}.hex").read_text().splitlines()
        payload = b"".join(int(w, 16).to_bytes(2, "little") for w in words)
        require(
            len(words) == image["words"] and sha256(payload).hexdigest() == image["sha256"],
            "firmware",
        )
        require(f"configure({engine},16'h{image['route']});" in setup, "routing")
    views = json.loads((HERE / "../../../results/build7/census/delay-inputs.json").read_text())
    require(
        record["inputs"] == views["inputs"]
        and record["delay"] == views["views"]["nom_slow_1p08V_125C"],
        "views",
    )
    require(inspect(root) == record["runs"], "result changed")
    print("PASS Two real Linux sessions and a separate slow-corner serial replay")
