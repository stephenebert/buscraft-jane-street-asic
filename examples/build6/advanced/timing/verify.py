# SPDX-License-Identifier: Apache-2.0
"""Recompute concurrency and responses using only the supplied pin records."""
import csv
import hashlib
import json
from pathlib import Path

if __package__:
    from .audit import check, load_events, require
    from .controls import controls
else:
    from audit import check, load_events, require
    from controls import controls

ROOT = Path(__file__).resolve().parent
VIEWS = ("rtl", "control", "fast", "typ", "slow")
STAGES = ("valid", "malformed", "recovery")
BUSES = ("can", "lin", "smbus")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def transitions(rows, column, mask):
    previous = None
    for row in rows:
        value = row[column] & mask
        if value != previous:
            yield row[0], value
        previous = value


def check_starts(reference, rows, shifts):
    # Reverse each time translation. Compare every host edge with the earlier
    # gate capture, independently of the simulator's schedule generator.
    for mask, shift in zip((1, 32, 192), shifts):
        actual = list(transitions(rows, 1, mask))
        expected = [(t + (shift if t else 0), v)
                    for t, v in transitions(reference, 1, mask)]
        require(actual == expected, f"host edges for mask {mask:02x}")


def decode_all(root):
    manifest = json.loads((root / "manifest.json").read_text())
    base = json.loads((root / "archive.json").read_text())
    require(sha(root / "archive.csv") == base["pins_sha256"], "archive hash")
    with (root / "archive.csv").open() as file:
        reference = [(int(r["cycle"])*25000, int(r["host"],16)) for r in csv.DictReader(file)]
    for name, image in base["images"].items():
        require(sha(root / "images" / name) == image["sha256"], name)
    require(len(manifest["schedules"]) == 6, "incomplete sweep")
    results = {}
    for name, shifts in manifest["schedules"].items():
        require(len(shifts) == 3, "missing start offset")
        loopbacks = {}
        reference_drive = {}
        results[name] = {}
        for view in VIEWS:
            path = root / "traces" / view / (name+".csv")
            rows = load_events(path)
            check_starts(reference, rows, shifts)
            data = check(path, require_drive=(name == "aligned"))
            for stage in STAGES:
                row = data[stage]
                for bus in BUSES:
                    for field, value in base["decoded"][stage][bus].items():
                        require(row[bus][field] == value, f"{name}/{view}/{stage}/{bus}/{field}")
            for mask in (2,4,8,16):
                pattern = [v for _,v in transitions(rows, 2, mask)]
                if view == "rtl":
                    loopbacks[mask] = pattern
                else:
                    require(pattern == loopbacks[mask], f"{view}/{name} changed CAN loopback mask {mask}")
            deltas = {}
            for bus, mask in zip(BUSES, (1,32,128)):
                edges = list(transitions(rows, 3, mask))[1:]
                if view == "control":
                    reference_drive[bus] = edges
                elif view not in ("rtl", "control"):
                    baseline = reference_drive[bus]
                    require([v for _,v in edges] == [v for _,v in baseline],
                            f"{name}/{view}/{bus} output edge pattern")
                    shift = [a-b for (a,_),(b,_) in zip(edges, baseline)]
                    require(any(s % 25000 for s in shift), f"no subcycle propagation seen on {bus}")
                    deltas[bus] = [min(shift), max(shift)]
            results[name][view] = dict(rounds=data, output_edge_delta_range_ps=deltas,
                                       rejected=controls(path, require_drive=(name == "aligned")))
    return results


def summarize(results):
    totals = {}
    for view in VIEWS:
        rounds = [group[view]["rounds"][s] for group in results.values() for s in STAGES]
        good = [row for row in rounds if row["can"]["ack"]]
        require(len(good) == 12 and len(rounds) == 18, "unexpected case count")
        active = [r["drive_overlap_ps"] for r in good if r["drive_overlap_ps"] > 0]
        totals[view] = dict(
            schedules=len(results), checked_bus_outcomes=len(rounds)*3,
            active_rounds=sum(r["transaction_overlap_ps"] > 0 for r in rounds),
            min_concurrent_window_ps=min(r["transaction_overlap_ps"] for r in rounds),
            good_rounds=len(good), malformed_rounds=len(rounds)-len(good),
            triple_low_rounds=len(active), min_nonzero_drive_ps=min(active),
            min_ack_guard_ps=min(min(r["can"]["leading_guard_ps"],r["can"]["trailing_guard_ps"]) for r in good),
            min_lin_sample_distance_ps=min(min(r["lin"]["min_before_sample_ps"],r["lin"]["min_after_sample_ps"]) for r in good),
            min_sda_before_rise_ps=min(r["smbus"]["min_before_scl_rise_ps"] for r in rounds),
            min_sda_after_fall_ps=min(r["smbus"]["min_after_scl_fall_ps"] for r in rounds))
    return totals


def run(root):
    results = decode_all(root)
    return dict(totals=summarize(results), schedules=results)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=ROOT,
                        help="extracted recording kit (defaults to the script directory)")
    ROOT = parser.parse_args().folder
    if not (ROOT/"SHA256SUMS").is_file():
        parser.error("provide the directory containing the extracted recording kit")
    for line in (ROOT/"SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ",1)
        require(sha(ROOT/name) == digest, "changed file "+name)
    report = run(ROOT)
    require(report == json.loads((ROOT / "results.json").read_text()), "replay mismatch")
    for view, row in report["totals"].items():
        print(f"{view}: {row['checked_bus_outcomes']} bus outcomes, "
              f"{row['active_rounds']} concurrent rounds, "
              f"{row['triple_low_rounds']} with simultaneous low replies")
