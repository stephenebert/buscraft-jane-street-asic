# SPDX-License-Identifier: Apache-2.0
"""Offline pin-only CAN decoder. No assembler, simulator or peer generator needed."""
import argparse
from bisect import bisect_right
import csv
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parents[2] / "results/build7/can_arbitration"
BIT = 8_000_000  # ps
LOCAL = 0x555


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(path):
    with path.open() as src:
        rows = csv.reader(src)
        require(next(rows) == ["t_ps", "request_n", "peer", "po", "oe"], "columns")
        return [(int(t), int(r), int(p), int(o, 16), int(e, 16)) for t, r, p, o, e in rows]


def plan(alternate):
    # Each entry specifies the initiating role, peer ID, peer payload and
    # deliberate fault. The expected transmitted byte depends on RX history.
    a, b, c, d = (0xAB, 0x33, 0xDC, 0x08) if alternate else (0x11, 0xA1, 0x5A, 0xCD)
    return [
        ("rx", 0x223, a, None),
        ("race", 0x155, b, None),
        ("retry", None, None, None),
        ("race", 0x554, c, None),
        ("retry", None, None, None),
        ("rx", 0x258, 0xC7, "bad_crc"),
        ("race", 0x755, None, None),
        ("tx", None, None, "no_ack"),
        ("retry", None, None, None),
        ("race", 0x455, 0x20, "bad_crc"),
        ("retry", None, None, None),
        ("rx", 0x123, d, None),
        ("tx", None, None, None),
    ]


def decode(raw):
    bits, stuff, pos = [], [], 0
    while len(bits) < 42:
        bits.append(raw[pos])
        pos += 1
        if pos >= 5 and len(set(raw[pos - 5 : pos])) == 1:
            require(raw[pos] != raw[pos - 1], "stuff violation")
            stuff.append(pos)
            pos += 1
    require(bits[0] == 0 and bits[12:19] == [0, 0, 0, 0, 0, 0, 1], "CAN header")
    # Polynomial division performed directly over the decoded bit array.
    work = bits.copy()
    for i in range(27):
        if work[i]:
            for offset in (0, 1, 5, 7, 8, 11, 12, 15):
                work[i + offset] ^= 1

    def number(seq):
        return int("".join(map(str, seq)), 2)

    return pos, number(bits[1:12]), number(bits[19:27]), number(bits[27:]), number(work), stuff


def inspect(rows, alternate=False):
    starts, requests, times = [], [], []
    idle, bus, req = 0, 1, 1
    for t, r, peer, po, oe in rows:
        require(t >= (times[-1] if times else 0), "time order")
        times.append(t)
        require(r in (0, 1) and peer in (0, 1) and oe & 0xDE == 0x5E, "pin direction")
        require(po & 0x21 == 0, "active high bus driver")
        if req and not r:
            requests.append(t)
        req = r
        level = int(peer and not (oe & 0x21))
        if level and not bus:
            idle = t
        if bus and not level and t - idle >= 10 * BIT:
            starts.append(t)
        bus = level
    require(times[0] == 0 and req and bus, "idle endpoints")
    scenario = plan(alternate)
    require(len(starts) == len(scenario), f"observed {len(starts)} frames")
    answers, published, pending = [], 0xA5, None
    max_error = 0
    for i, (start, spec) in enumerate(zip(starts, scenario)):
        kind, other, data, fault = spec
        until = starts[i + 1] if i + 1 < len(starts) else times[-1]
        if kind in ("race", "tx"):
            require(requests and 0 < start - requests.pop(0) < BIT // 8, "missing start request")
            require(pending is None, "new request overtook retry")
            pending = published
        if kind == "retry":
            require(pending is not None, "unsolicited retry")
        samples = [rows[bisect_right(times, start + j * BIT + BIT // 2) - 1] for j in range(60)]
        peer = [row[2] for row in samples]
        tx = [int(not (row[4] & 32)) for row in samples]
        ack = [int(not (row[4] & 1)) for row in samples]
        raw = [a & b & c for a, b, c in zip(peer, tx, ack)]
        n, ident, byte, crc, residue, stuff = decode(raw)
        local = other is None or (kind == "race" and LOCAL < other)
        require(ident == (LOCAL if local else other), "wrong arbitration winner")
        require(byte == (pending if local else data), f"wrong payload in frame {i+1}")
        require(residue == int(fault == "bad_crc"), "CRC residue")
        require(until - start >= (n + 13) * BIT, "short intermission")
        slot = n + 1
        require(raw[n] == 1 and all(raw[n + 2 : n + 13]), "delimiter, EOF or intermission")
        require(
            ack[:slot] == [1] * slot and ack[slot] == int(local or bool(fault)),
            "missing or unsolicited local ACK",
        )
        require(peer[slot] == int(not local or bool(fault)) and tx[slot] == 1, "peer ACK")
        require(ack[n + 2 : n + 13] == [1] * 11, "ACK not released")

        loss = None
        if kind == "race":
            loss = 12 - (LOCAL ^ other).bit_length()  # 1-based, MSB first
            for wire, node in ((peer, other), (tx, LOCAL)):
                prefix = [0] + [int(x) for x in f"{node:011b}"]
                require(wire[: loss + 1] == prefix[: loss + 1], "wrong contender prefix")
        # Distinguish each contributor even if another low hides a wrong drive.
        last_tx = None
        for t, _, ext, _, oe in rows[
            bisect_right(times, start) - 1 : bisect_right(times, until - 1)
        ]:
            dt = t - start
            active = bool(oe & 32)
            require(not (oe & 1 and active), "simultaneous ACK and TX drive")
            if not local and (loss is None or dt >= loss * BIT + BIT // 4):
                require(not active, "TX drove after loss or during receive")
            if active != last_tx:
                delta = abs(dt - round(dt / BIT) * BIT)
                require(delta <= 50_000, "off-boundary TX edge")
                max_error = max(max_error, delta)
                last_tx = active
            if (
                local
                and (loss is None or dt >= loss * BIT + BIT // 4)
                and not slot * BIT <= dt < (slot + 1) * BIT
            ):
                require(ext, "peer drove outside its ACK")
            if oe & 1:
                require(
                    not local and not fault and slot * BIT <= dt < (slot + 1) * BIT,
                    "ACK drive outside valid slot",
                )
            if dt >= n * BIT + BIT // 4:
                require(not active, "TX drove a trailer bit")
            if dt >= (slot + 1) * BIT + BIT // 4:
                require(ext and not (oe & 33), "dominant during intermission")
        if not local and not fault:
            published = byte ^ 0xA5
        if local and not fault:
            pending = None
        answers.append(
            dict(
                frame=i + 1,
                start=kind,
                winner="node" if local else "peer",
                id=f"{ident:03X}",
                data=f"{byte:02X}",
                crc=f"{crc:04X}",
                fault=fault,
                ack=("peer" if local else "node") if not fault else None,
                first_differing_id_bit=loss,
                stuffed_positions=stuff,
            )
        )
    require(not requests and pending is None, "unaccounted start or incomplete retry")
    return answers, max_error, starts


def verify(rows, alternate=False):
    answers, maximum, starts = inspect(rows, alternate)
    ack_edges = [row[0] for prev, row in zip(rows, rows[1:]) if (row[4] ^ prev[4]) & 1]
    slots = [
        t + (43 + len(frame["stuffed_positions"])) * BIT
        for t, frame in zip(starts, answers)
        if frame["ack"] == "node"
    ]
    require(len(ack_edges) == 2 * len(slots), "extra or missing ACK transition")
    pulses = []
    for slot, on, off in zip(slots, ack_edges[::2], ack_edges[1::2]):
        require(slot <= on < slot + BIT // 2 < off <= slot + BIT, "ACK slot overlap")
        pulses.append(dict(assertion_ps=on - slot, release_ps=off - slot))
    # Negative controls use the unmodified external traffic. A spurious drive
    # inside the winner's dominant bit is invisible on the resolved wire.
    mutants = {
        "erase_first_ack": [(t, r, p, o, e & ~1 if t < starts[1] else e) for t, r, p, o, e in rows],
        "drive_after_loss": [
            (t, r, p, o, e | 32 if starts[1] + BIT * 2 < t < starts[1] + BIT * 3 and not p else e)
            for t, r, p, o, e in rows
        ],
    }
    errors = {}
    for name, mutated in mutants.items():
        require(rows != mutated, "empty mutation " + name)
        try:
            inspect(mutated, alternate)
        except ValueError as exc:
            errors[name] = str(exc)
        else:
            raise ValueError("accepted mutation " + name)
    return answers, dict(
        rows=len(rows),
        max_tx_edge_displacement_ps=maximum,
        starts_ps=starts,
        node_ack_offsets_ps=pulses,
        mutations_rejected=errors,
    )


def compare(rtl, gates):
    """Project out auxiliary pin changes and compare every CAN driver event."""

    def bus_trace(rows):
        events = []
        for t, r, p, _, e in rows:
            if not events or events[-1][1:] != (r, p, e):
                events.append((t, r, p, e))
        return events

    def settle(rows):
        return list({row[0]: row[1:] for row in rows}.items())

    a, b = bus_trace(rtl), bus_trace(gates)
    require(a == b, "RTL/functional gate bus mismatch")
    u, v = settle(rtl), settle(gates)
    require(len(u) == len(v), "settled event count")
    deltas = []
    for (t, x), (s, y) in zip(u, v):
        require(x == y and abs(t - s) <= 20_000, "auxiliary pin disagreement")
        deltas.append(abs(t - s))
    return dict(
        bus_records=len(a),
        settled_records=len(u),
        auxiliary_shifted_records=sum(bool(d) for d in deltas),
        max_auxiliary_shift_ps=max(deltas),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=RESULTS)
    directory = parser.parse_args().results
    receipt = json.loads((directory / "receipt.json").read_text())
    require(
        set(receipt["runs"])
        == {
            "rtl",
            "gates",
            "alternate-rtl",
            "alternate-gates",
            "nom_fast_1p32V_m40C",
            "nom_slow_1p08V_125C",
            "nom_typ_1p20V_25C",
        },
        "missing or unexpected run",
    )
    for name, expected in receipt["files"].items():
        require(sha256((HERE / name).read_bytes()).hexdigest() == expected, name)
    for name, entry in receipt["runs"].items():
        path = directory / (name + ".csv")
        require(sha256(path.read_bytes()).hexdigest() == entry["sha256"], name + " hash")
        alt = name.startswith("alternate-")
        frames, checks = verify(read(path), alt)
        require(frames == receipt["alternate" if alt else "primary"], name + " frames")
        require(checks == entry["checks"], name + " checks")
        print(name, len(frames), "frames OK, both altered captures rejected")
    for series in ("primary", "alternate"):
        prefix = "" if series == "primary" else "alternate-"
        comparison = compare(*(read(directory / (prefix + m + ".csv")) for m in ("rtl", "gates")))
        require(comparison == receipt["comparison"][series], series + " gate comparison")


if __name__ == "__main__":
    main()
