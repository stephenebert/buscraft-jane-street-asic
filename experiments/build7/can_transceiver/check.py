# SPDX-License-Identifier: Apache-2.0
"""Check recorded transceiver pins with the Python standard library alone."""
import argparse
from bisect import bisect_right
import csv
from hashlib import sha256
import json
from pathlib import Path

from ..can_arbitration.check import BIT, LOCAL, decode, plan, require

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parents[2] / "results/build7/can_transceiver"
DELAY = 80_000  # ps from ideal bus to RXD


def read(path):
    with path.open() as src:
        rows = csv.reader(src)
        require(next(rows) == ["t_ps", "request_n", "peer", "txd", "rxd", "oe"], "columns")
        return [
            (int(t), int(r), int(p), int(tx), int(rx), int(e, 16)) for t, r, p, tx, rx, e in rows
        ]


def inspect(rows, alternate):
    times, requests, expected, observed, starts = [], [], [], [], []
    bus = rxd = req = 1
    last_idle = 0
    for t, request, peer, tx, rx, oe in rows:
        require(t >= (times[-1] if times else 0), "event order")
        times.append(t)
        require(oe == 0x7E, "RXD must remain input and TXD output")
        require({request, peer, tx, rx} <= {0, 1}, "invalid levels")
        if req and not request:
            requests.append(t)
        req = request
        if peer & tx != bus:
            bus = peer & tx
            expected.append((t + DELAY, bus))
        if rx != rxd:
            observed.append((t, rx))
            if rx:
                last_idle = t
            elif t - last_idle >= 10 * BIT:
                starts.append(t - DELAY)
            rxd = rx
    require(times[0] == 0 and req and bus and rxd, "endpoint")
    require(expected == observed, "incorrect RXD feedback")
    scenario = plan(alternate)
    require(len(starts) == len(scenario), "frame count")
    pending, published, frames, offsets = None, 0xA5, [], []
    max_error = 0

    def at(when):
        return rows[bisect_right(times, when) - 1]

    for i, (start, (kind, other, data, fault)) in enumerate(zip(starts, scenario)):
        stop = starts[i + 1] if i + 1 < len(starts) else times[-1]
        if kind in ("race", "tx"):
            require(
                requests and 0 < start - requests.pop(0) < BIT // 8 and pending is None,
                "unexpected or unrequested send",
            )
            pending = published
        if kind == "retry":
            require(pending is not None, "retry without pending data")
        samples = [at(start + j * BIT + BIT // 2) for j in range(60)]
        peer, tx, rx = ([row[k] for row in samples] for k in (2, 3, 4))
        n, ident, byte, crc, residue, stuff = decode(rx)
        local = other is None or (kind == "race" and LOCAL < other)
        require(ident == (LOCAL if local else other), "identifier")
        require(byte == (pending if local else data), "wrong pending or delivered byte")
        require(residue == int(fault == "bad_crc"), "CRC residue")
        require(stop - start >= (n + 13) * BIT and rx[n] and all(rx[n + 2 : n + 13]), "trailer")
        slot = n + 1
        node_ack = not local and not fault
        require(tx[slot] == int(not node_ack), "incorrect node ACK")
        require(peer[slot] == int(not local or bool(fault)), "incorrect peer ACK")
        loss = None
        if kind == "race":
            loss = 12 - (LOCAL ^ other).bit_length()
            for contribution, node in ((peer, other), (tx, LOCAL)):
                prefix = [0] + [int(c) for c in f"{node:011b}"]
                require(contribution[: loss + 1] == prefix[: loss + 1], "contender prefix")
        edges = []
        previous = 1
        for t, _, ext, out, _, _ in rows[
            bisect_right(times, start) - 1 : bisect_right(times, stop - 1)
        ]:
            dt = t - start
            in_slot = slot * BIT <= dt < (slot + 1) * BIT
            after_loss = loss is None or dt >= loss * BIT + BIT // 4
            if not local and after_loss and not (in_slot and node_ack):
                require(out == 1, "TXD dominant after loss or during receive")
            if local and after_loss and not (in_slot and not fault):
                require(ext == 1, "peer drove outside ACK")
            if dt >= n * BIT + BIT // 4 and not in_slot:
                require(ext and out, "dominant trailer")
            if previous != out:
                if in_slot:
                    edges.append(dt - slot * BIT)
                else:
                    error = abs(dt - round(dt / BIT) * BIT)
                    require(error <= 50_000, "misaligned TXD edge")
                    max_error = max(max_error, error)
                previous = out
        if node_ack:
            require(len(edges) == 2 and edges[0] < BIT // 2 < edges[1], "ACK pulse")
            offsets.append(edges)
            published = byte ^ 0xA5
        else:
            require(not edges, "extra ACK edge")
        if local and not fault:
            pending = None
        frames.append(
            dict(
                id=f"{ident:03X}",
                byte=f"{byte:02X}",
                crc=f"{crc:04X}",
                stuff=stuff,
                winner="node" if local else "peer",
                ack=None if fault else ("peer" if local else "node"),
                differing_id_bit=loss,
                start=kind,
                fault=fault,
            )
        )
    require(not requests and pending is None, "unresolved request")
    return frames, dict(
        starts_ps=starts,
        rxd_edges=len(observed),
        ack_offsets_ps=offsets,
        max_data_edge_displacement_ps=max_error,
    )


def verify(rows, alternate=False):
    frames, report = inspect(rows, alternate)
    starts = report["starts_ps"]
    # Remove the node's first ACK, including the corresponding RXD echo.
    first = starts[0] + (43 + len(frames[0]["stuff"])) * BIT
    erased = [
        (t, r, p, 1, 1, e) if first <= t < first + BIT + DELAY else (t, r, p, x, y, e)
        for t, r, p, x, y, e in rows
    ]
    # Insert a hidden dominant drive under the winner's low identifier bit.
    hidden = list(rows)
    for j, level in ((1, 0), (3, 1)):
        t = starts[1] + 2 * BIT + j * BIT // 4
        k = bisect_right([row[0] for row in hidden], t)
        _, r, p, _, rx, e = hidden[k - 1]
        require(p == 0, "mutation not masked by peer")
        hidden.insert(k, (t, r, p, level, rx, e))
    errors = {}
    for name, mutated in (
        ("missing_ack", erased),
        ("hidden_drive", hidden),
        ("drive_rxd", [(*rows[0][:5], 0x7F), *rows[1:]]),
        ("disconnected_rxd", [(t, r, p, x, x, e) for t, r, p, x, _, e in rows]),
    ):
        try:
            inspect(mutated, alternate)
        except ValueError as exc:
            errors[name] = str(exc)
        else:
            raise ValueError("accepted " + name)
    report["rejected"] = errors
    return frames, report


def control(reference, wrong):
    """A read-route change should expose a full, masked TXD pulse after loss."""
    _, checks = inspect(reference, False)
    race = checks["starts_ps"][1]
    edge = race + 2 * BIT
    require(
        [r for r in wrong if r[0] < edge] == [r for r in reference if r[0] < edge],
        "control diverged before the alleged missed loss",
    )
    low = [r for r in wrong if edge <= r[0] < edge + BIT]
    require(
        low and low[0][0] == edge and all(r[2:] == (0, 0, 0, 0x7E) for r in low),
        "missing hidden TXD pulse",
    )
    require(any(r[0] == edge + BIT and r[3] == 1 for r in wrong), "missing pulse end")
    require(
        all(r[3] == 1 for r in reference if edge - BIT <= r[0] < edge + BIT),
        "nominal failed to yield",
    )
    return dict(route="576D", first_divergence_ps=edge, hidden_dominant_ps=BIT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=RESULTS)
    root = parser.parse_args().results
    receipt = json.loads((root / "receipt.json").read_text())
    modes = {
        "control-rtl",
        "control-gates",
        "rtl",
        "gates",
        "alternate-rtl",
        "alternate-gates",
        "nom_fast_1p32V_m40C",
        "nom_slow_1p08V_125C",
        "nom_typ_1p20V_25C",
    }
    require(set(receipt["runs"]) == modes, "missing run")
    require(receipt["rxd_delay_ps"] == DELAY and receipt["bit_rate"] == 10**12 // BIT, "bit timing")
    for prefix in ("", "alternate-", "control-"):
        require(
            receipt["runs"][prefix + "rtl"]["sha256"]
            == receipt["runs"][prefix + "gates"]["sha256"],
            "RTL and functional gates differ",
        )
    for name, digest in receipt["files"].items():
        require(sha256((HERE / name).read_bytes()).hexdigest() == digest, name)
    for mode, expected in receipt["runs"].items():
        path = root / (mode.replace("gates", "rtl") + ".csv")
        require(sha256(path.read_bytes()).hexdigest() == expected["sha256"], mode + " capture")
        if mode.startswith("control-"):
            require(
                control(read(root / "rtl.csv"), read(path)) == expected["checks"],
                "misroute control",
            )
            print(mode, "hidden dominant pulse detected")
            continue
        alt = mode.startswith("alternate-")
        frames, report = verify(read(path), alt)
        require(
            frames == receipt["alternate" if alt else "primary"] and report == expected["checks"],
            mode + " result",
        )
        print(mode, len(frames), "frames, four mutations rejected")


if __name__ == "__main__":
    main()
