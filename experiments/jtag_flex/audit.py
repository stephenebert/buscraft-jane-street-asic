#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Decode public pins and host readback independently of the TAP fixture."""
import bisect
import csv
from pathlib import Path

TRANSITIONS = {
    "reset": ("idle", "reset"), "idle": ("idle", "select_dr"),
    "select_dr": ("capture_dr", "select_ir"),
    "capture_dr": ("shift_dr", "exit1_dr"),
    "shift_dr": ("shift_dr", "exit1_dr"),
    "exit1_dr": ("pause_dr", "update_dr"),
    "pause_dr": ("pause_dr", "exit2_dr"),
    "exit2_dr": ("shift_dr", "update_dr"),
    "update_dr": ("idle", "select_dr"),
    "select_ir": ("capture_ir", "reset"),
    "capture_ir": ("shift_ir", "exit1_ir"),
    "shift_ir": ("shift_ir", "exit1_ir"),
    "exit1_ir": ("pause_ir", "update_ir"),
    "pause_ir": ("pause_ir", "exit2_ir"),
    "exit2_ir": ("shift_ir", "update_ir"),
    "update_ir": ("idle", "select_dr"),
}


def bits(value, width):
    return [(value >> i) & 1 for i in range(width)]


def audit(folder, engine, idcode, bypass_tx):
    folder = Path(folder)
    rows = [{k: int(v, 10 if k == "time_ns" else 16) for k, v in r.items()}
            for r in csv.DictReader((folder / "pins.csv").open())]
    readback = [{k: int(v) for k, v in r.items()}
                for r in csv.DictReader((folder / "readback.csv").open())]
    errors = []
    check = lambda condition, message: errors.append(message) if not condition else None
    base, upin = engine * 4, (1 - engine) * 4
    mask, tdo_mask = 7 << base, 1 << (base + 3)
    state, instruction, scans, scan, edges = "reset", 14, [], None, []
    high_ns, low_ns, last_rise, last_fall = [], [], None, None
    for previous, row in zip(rows, rows[1:]):
        check(not row["oe"] & tdo_mask, "controller drove TDO")
        pck, ck = (previous["inputs"] >> base) & 1, (row["inputs"] >> base) & 1
        # The released TCK wire is externally low in the TAP connection. The
        # generic input fixture pulls unused pins high, so ignore disabled CK.
        pck = pck if previous["oe"] & (1 << base) else 0
        ck = ck if row["oe"] & (1 << base) else 0
        if pck and ck:
            check((previous["pins"] & (6 << base)) == (row["pins"] & (6 << base)),
                  "TMS or TDI changed during TCK high")
        if pck and not ck:
            if last_rise is not None:
                high_ns.append(row["time_ns"] - last_rise)
            last_fall = row["time_ns"]
        if pck or not ck:
            continue
        check(row["oe"] & mask == mask, "incomplete JTAG output enables at clock")
        if last_fall is not None:
            low_ns.append(row["time_ns"] - last_fall)
        last_rise = row["time_ns"]
        tms, tdi, tdo = [(row["inputs"] >> (base + b)) & 1 for b in (1, 2, 3)]
        edges.append(dict(time_ns=row["time_ns"], state=state, tms=tms, tdi=tdi, tdo=tdo))
        if state == "reset":
            instruction = 14
        if state in ("capture_ir", "capture_dr"):
            scan = dict(kind="ir" if state == "capture_ir" else "dr",
                        instruction=instruction, tdi=[], tdo=[], times=[])
            scans.append(scan)
        if state in ("shift_ir", "shift_dr"):
            check(scan is not None, "shift without capture")
            if scan is not None:
                scan["tdi"].append(tdi)
                scan["tdo"].append(tdo)
                scan["times"].append(row["time_ns"])
        state = TRANSITIONS[state][tms]
        if state == "update_ir" and scan is not None:
            instruction = sum(v << i for i, v in enumerate(scan["tdi"]))
    check(len(edges) == 74, f"expected 74 TCK edges, saw {len(edges)}")
    check(len(edges) >= 5 and [e["tms"] for e in edges[:5]] == [1] * 5,
          "missing five high-TMS reset clocks")
    check(state == "idle", f"TAP ended in {state}")
    check([(s["kind"], len(s["tdo"])) for s in scans] == [("dr", 32), ("ir", 4), ("dr", 16)],
          "incorrect IR/DR scan sequence or lengths")
    if len(scans) == 3:
        check(scans[0]["tdo"] == bits(idcode, 32), "IDCODE pin bits differ")
        check(scans[0]["tdi"] == [0] * 32, "IDCODE input bits differ")
        check(scans[1]["tdo"] == [1, 0, 0, 0], "IR capture bits differ")
        check(scans[1]["tdi"] == [1] * 4, "BYPASS instruction bits differ")
        check(scans[2]["instruction"] == 15, "BYPASS was not selected")
        check(scans[2]["tdi"] == bits(bypass_tx, 16), "BYPASS input bits differ")
        check(scans[2]["tdo"] == [0] + bits(bypass_tx, 16)[:-1], "BYPASS one-bit delay differs")
    tagged = {r["tag"]: r["rx"] for r in readback if r["tag"]}
    check(set(tagged) == {10, 11, 12, 13, 20, 30, 31}, "missing host readback")
    if set(tagged) == {10, 11, 12, 13, 20, 30, 31}:
        check(sum(tagged[10+i] << (8*i) for i in range(4)) == idcode, "IDCODE host readback differs")
        check(tagged[20] >> 4 == 1, "IR host readback differs")
        check(tagged[30] | tagged[31] << 8 == (bypass_tx << 1) & 65535, "BYPASS host readback differs")
    check(high_ns and min(high_ns) >= 200, "TCK high phase below programmed bound")
    check(low_ns and min(low_ns) >= 400, "TCK low phase below programmed bound")

    # Decode repeating 8-N-1 UART from public pin levels, independently of its
    # instruction words. Start edges are separated by a full frame before the
    # next falling edge can qualify, so transitions inside data are ignored.
    times = [r["time_ns"] for r in rows]
    for receipt in readback:
        index = bisect.bisect_left(times, receipt["time_ns"])
        check(index < len(rows), "readback has no following pin observation")
        if index < len(rows):
            row = rows[index]
            check(not row["pins"] & (1 << base), "TCK high at readback pause")
            check(row["oe"] & mask == mask, "JTAG output enable absent at readback pause")
            check(row["status"] & 0xe0 == 0x60, "readback did not occur while running and paused")
    def level_at(t):
        return (rows[bisect.bisect_right(times, t)-1]["inputs"] >> upin) & 1
    uart, earliest, period = [], 0, 64 * 50
    for prev, row in zip(rows, rows[1:]):
        if not row["oe"] & (1 << upin):
            continue
        before, now = (prev["inputs"] >> upin) & 1, (row["inputs"] >> upin) & 1
        t = row["time_ns"]
        if not before or now or t < earliest or t + 10*period >= times[-1]:
            continue
        samples = [level_at(t + (j + 0.5)*period) for j in range(10)]
        check(samples[0] == 0 and samples[9] == 1, "UART framing error")
        value = sum(samples[j+1] << j for j in range(8))
        check(value == b"JG"[len(uart) % 2], "UART byte sequence differs")
        # Every physical data transition must fall on a bit boundary; allow
        # the one-cycle phase of the sampled pin trace itself, which cancels
        # between edges. This also checks the nominal 64-clock bit period.
        for p, q in zip(rows, rows[1:]):
            if t <= q["time_ns"] < t + 10*period:
                check(q["oe"] & (1 << upin), "UART output disabled inside frame")
            if t < q["time_ns"] < t + 9*period and ((p["inputs"] ^ q["inputs"]) >> upin) & 1:
                check((q["time_ns"]-t) % period == 0, "UART bit duration differs")
        uart.append(dict(time_ns=t, value=value))
        earliest = t + 10*period
    overlap = [u for u in uart if edges and edges[0]["time_ns"] <= u["time_ns"]
               and u["time_ns"] + 10*period <= edges[-1]["time_ns"]]
    check(len(overlap) >= 2, "fewer than two complete UART frames during JTAG work")
    check(not (rows[-1]["oe"] & (15 << base)), "JTAG directions remain enabled after STOP")
    return dict(status="passed" if not errors else "failed", errors=sorted(set(errors)),
                tck_edges=len(edges), scans=scans, high_ns=sorted(set(high_ns)),
                minimum_low_ns=min(low_ns) if low_ns else None,
                uart_frames=len(uart), uart_frames_during_jtag=len(overlap),
                uart_bytes=[u["value"] for u in uart], host_readback=tagged)
