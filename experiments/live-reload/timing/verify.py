# SPDX-License-Identifier: Apache-2.0
"""Check the recorded events and decode both directions of the reload."""
import argparse
from hashlib import sha256
import json
import re
from pathlib import Path
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from check import check_control, check_run, req

PERIOD = 20_000  # ps
SAMPLES = 224_100
MANIFEST = HERE.parents[2] / "results/build7/census/delay-inputs.json"


def parse(data):
    rows = []
    last = -1
    for line in data.splitlines():
        when, pads, oe = line.split()
        t = int(when)
        req(last <= t < SAMPLES * PERIOD and t >= 0, "event time")
        req(len(pads) == len(oe) == 8 and not set(pads + oe) - {48, 49}, "unknown pad")
        rows.append((t, int(pads, 2), int(oe, 2)))
        last = t
    req(rows[0][0] == 0, "capture origin")
    return rows


def sampled(rows):
    # Capture starts at a falling edge. The first rising edge is 10 ns later.
    out = bytearray()
    pos = 0
    for t in range(PERIOD // 2, SAMPLES * PERIOD, PERIOD):
        while pos + 1 < len(rows) and rows[pos + 1][0] <= t:
            pos += 1
        out.extend(rows[pos][1:])
    return bytes(out)


def peers(rows):
    # Preserve the timestamp and order of every recorded change, including
    # multiple changes in one clock. Ignore only changes confined to pins 0–1.
    out = []
    for t, pads, oe in rows:
        req((oe & 0xF4) == 0x90, "unexpected drive on a peer pin")
        pair = (pads & 0xFC, oe & 0xFC)
        if not out or pair != out[-1][1:]:
            out.append((t, *pair))
    return out


def compare(control, swap):
    req(peers(control) == peers(swap), "peer transition differs")


def negative_controls(control, swap):
    # Put a 1 ps MISO enable pulse between two sample points during the
    # first reload. Also try moving one marker transition by just 1 ps.
    i = next(
        i
        for i, (t, _, _) in enumerate(swap)
        if 600_000_000 < t < 1_000_000_000
        and swap[i + 1][0] > t + 2
        and (swap[i - 1][1] ^ swap[i][1]) & 16
        and t % PERIOD < PERIOD - 3
    )
    t, p, o = swap[i]
    pulse = swap[: i + 1] + [(t + 1, p, o ^ 8), (t + 2, p, o)] + swap[i + 1 :]
    moved = swap[:i] + [(t + 1, p, o)] + swap[i + 1 :]
    ref = sampled(swap)
    for altered in (pulse, moved):
        req(sampled(altered) == ref, "negative control changed a clock sample")
        try:
            compare(control, altered)
        except ValueError:
            continue
        raise ValueError("missed an altered transition")


def measure(rows):
    pad_changes, oe_changes = [0] * 8, [0] * 8
    displacements = []
    intervals = set()
    for (_, p, o), (u, q, e) in zip(rows, rows[1:]):
        for i in range(2, 8):
            for kind, changed, totals in [
                ("pad", p ^ q, pad_changes),
                ("enable", o ^ e, oe_changes),
            ]:
                if changed & (1 << i):
                    totals[i] += 1
                    # No extra transitions hidden inside one sample interval
                    # even if the control and swap had the same transient.
                    index = (u + PERIOD // 2) // PERIOD
                    key = (kind, i, index)
                    req(0 < index < SAMPLES and key not in intervals, "unobserved transition")
                    intervals.add(key)
        # Pin 4 is always driven and toggles under program control.
        if (p ^ q) & 16:
            delta = (u - PERIOD // 2) % PERIOD
            req(0 < delta < PERIOD // 2, "expected delayed marker")
            displacements.append(delta)
    req(len(displacements) == 4438, "marker count")
    # The master drives MOSI, clock and chip select. Count only MISO,
    # marker, UART and the chip's enables when reporting target changes.
    target = sum(pad_changes[i] for i in (3, 4, 7)) + sum(oe_changes)
    return dict(
        target_transitions=target,
        pad_transitions_2_to_7=pad_changes[2:],
        enable_transitions_2_to_7=oe_changes[2:],
        marker_after_rising_edge_ps=[min(displacements), max(displacements)],
    )


def inspect(packet):
    manifest = json.loads(MANIFEST.read_bytes())
    views = manifest["views"]
    with ZipFile(HERE.parent / "captures.zip") as ref:
        rtl = {"control": ref.read("rtl/control.bin"), "swap": ref.read("rtl/start-0000.bin")}
    results = {}
    with ZipFile(packet) as z:
        names = [
            f"{corner}/{label}/{file}"
            for corner in views
            for label in ["control", "swap"]
            for file in ["edges.txt", "pins.bin", "run.log"]
        ]
        req(sorted(z.namelist()) == sorted(names), "missing or duplicate recording")
        for name, view in views.items():
            rows, samples, hashes, logs = {}, {}, {}, {}
            for label in ["control", "swap"]:
                prefix = name + "/" + label
                events = z.read(prefix + "/edges.txt")
                raw = z.read(prefix + "/pins.bin")
                log = z.read(prefix + "/run.log")
                logs[label] = log.decode("ascii")
                diagnostics = [
                    line
                    for line in logs[label].splitlines()
                    if re.search("warning|error|fatal|unable to", line, re.I)
                ]
                req(
                    len(diagnostics) == len(set(diagnostics)) == view["skipped_sections"]
                    and all(
                        x.startswith(f"SDF WARNING: ../{name}.sdf:")
                        and x.endswith("TIMINGCHECK not supported.")
                        for x in diagnostics
                    ),
                    "unexpected SDF diagnostics",
                )
                req(log.endswith(b"Done 140 frames\n"), "incomplete run")
                hashes[label] = dict(
                    events=sha256(events).hexdigest(),
                    log=sha256(log).hexdigest(),
                    samples=sha256(raw).hexdigest(),
                )
                rows[label] = parse(events)
                samples[label] = raw
                req(raw == rtl[label], "rising-edge samples differ from phase zero RTL")
                req(sampled(rows[label]) == raw, "event stream versus rising-edge samples")
            compare(rows["control"], rows["swap"])
            negative_controls(rows["control"], rows["swap"])
            check_control(samples["control"])
            starts = check_run(samples["control"], samples["swap"], logs["swap"], 0)
            req("reload " not in logs["control"], "reload during control")
            counts = measure(peers(rows["swap"]))
            results[name] = dict(
                sdf_sha256=view["adapted"], sha256=hashes, reload_starts=list(starts), **counts
            )
            print(name, "PASS, matching peer transitions and enables")
    ranges = [
        results[corner]["marker_after_rising_edge_ps"]
        for corner in ["nom_fast_1p32V_m40C", "nom_typ_1p20V_25C", "nom_slow_1p08V_125C"]
    ]
    req(ranges[0][1] < ranges[1][0] and ranges[1][1] < ranges[2][0], "unexpected corner ordering")
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("packet", nargs="?", type=Path, default=HERE / "captures.zip")
    report = inspect(p.parse_args().packet)
    expected = json.loads((HERE / "results.json").read_bytes())
    req(report == expected["corners"], "saved results")
    req(
        sha256(MANIFEST.read_bytes()).hexdigest() == expected["delay_inputs_sha256"],
        "delay inventory",
    )
    for path in [
        HERE / "timed.sv",
        HERE.parent / "pilot.sv",
        HERE.parents[1] / "hx711_timing/loader_tasks.vh",
    ]:
        req(
            sha256(path.read_bytes()).hexdigest() == expected["source_sha256"][path.name], path.name
        )
    print("PASS, both sub-cycle alterations rejected at all three corners.")


if __name__ == "__main__":
    main()
