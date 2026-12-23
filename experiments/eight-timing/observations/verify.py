# SPDX-License-Identifier: Apache-2.0
"""Replay the original time and functional scores. Does not require a simulator."""

from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import argparse
import csv
import json
import sys

DIR = Path(__file__).resolve().parent
F = DIR.parent
ROOT = F.parents[1]
# The original scorer imports its siblings from the registration directory.
# ruff: noqa: E402
sys.path.insert(0, str(F))
from forecast import CORNERS, ENGINES, check, digest, forecast_at
from fixture import timed
from score import load, transitions, score
from run import ORDER
from draw import sample, schedule, verify


def get(name):
    return json.loads((DIR / name).read_bytes())


def inspect_capture(output, role, name, choice, build, since, archive):
    p = output / role / name
    rc = json.loads((p / "receipt.json").read_text())
    check(
        since
        < datetime.fromisoformat(rc["started_utc"])
        < datetime.fromisoformat(rc["finished_utc"]),
        "recorded chronology",
    )
    check(
        rc["view"].startswith("nom_" + name + "_")
        and rc["wire_mode"] == build["wire_mode"]
        and rc["route"] == "ba98"
        and rc["frequency_hz"] == 50_000_000,
        "view",
    )
    spec = build["views"][rc["view"]]
    check(
        rc["compile_receipt_sha256"] == digest(F / "build.json")
        and rc["runner_sha256"] == digest(F / "fixture/timed.py")
        and rc["sdf_sha256"] == spec["adapted"],
        "build",
    )
    check(
        rc["omitted_macro_checks"] == len(spec["omitted_macro_checks"]) == 5
        and rc["skipped_sections"] == spec["skipped_sections"] == 3044,
        "timing-check scope",
    )
    for filename in ["pins.csv", "clock.txt", "readback.csv"]:
        check(digest(p / filename) == rc[Path(filename).stem + "_sha256"], filename)
    check(
        list(map(int, (p / "clock.txt").read_text().split()))
        == [rc["clock_rise_ps"], rc["clock_fall_ps"]],
        "clock guard",
    )
    check(
        get("log-hashes.json")[f"{role}/{name}/simulation.log"]
        == digest(p / "simulation.log"),
        "normalized log",
    )
    status = timed.check_log(
        p / "simulation.log",
        3044,
        rc["words"],
        rc["engine"],
        rc["delay_ps"],
        rc["end_cycle"],
    )
    check(
        rc["final_status"] == status and rc["running"] == (int(status, 16) >> 5 == 1),
        "status",
    )
    records, case = load(role, choice["index"])
    check(
        case["host"] == digest(p.parent / "host.txt")
        and case["expected"] == digest(p.parent / "expect.json")
        and case["cycles"] == rc["end_cycle"]
        and rc["end_ps"] == rc["end_cycle"] * 20_000 + rc["delay_ps"]
        and rc["peer_events"] == len((p.parent / "host.txt").read_text().splitlines())
        and rc["words"] == records["words"],
        "host and words",
    )
    expected = (
        (archive / "experiments/build7/receive_eight/handins" / role / "image.hex")
        .read_text()
        .split()
    )
    read = ["operation,address,word", "25,-1,0701"] + [
        f"26,{idx},{int(word, 16):04x}" for idx, word in enumerate(expected)
    ]
    check((p / "readback.csv").read_text().splitlines() == read, "readback")


def check_attempts(output, since):
    """Use the three incomplete starts only to check the identity of the replay."""
    with ZipFile(DIR / "interrupted.zip") as z:
        for corner in CORNERS:
            final = output / "dali" / corner
            rc = json.loads((final / "receipt.json").read_bytes())
            last = since
            for label in ("first", "second", "third"):
                base = f"{label}/{corner}/"
                old = json.loads(z.read(base + "receipt.json"))
                started = datetime.fromisoformat(old["started_utc"])
                check(
                    last < started < datetime.fromisoformat(rc["started_utc"]),
                    "attempt order",
                )
                last = started
                check(
                    old["status"] == "running"
                    and all(
                        rc[k] == v
                        for k, v in old.items()
                        if k not in ("started_utc", "status")
                    ),
                    "different retry settings",
                )
                for name, field in (
                    ("image.hex", "image_sha256"),
                    ("host.txt", "peer_sha256"),
                ):
                    check(
                        sha256(z.read(base + name)).hexdigest() == rc[field],
                        "different retry inputs",
                    )
                log = z.read(base + "simulation.log")
                check(
                    (final / "simulation.log").read_bytes().startswith(log),
                    "log prefix",
                )
                if label != "second":
                    check(
                        (final / "readback.csv").read_bytes()
                        == z.read(base + "readback.csv"),
                        "retry readback",
                    )
                    prefix = z.read(base + "pins.csv")
                    expected_rows = (
                        (274 if corner == "slow" else 278)
                        if label == "first"
                        else (149 if corner == "typ" else 150)
                    )
                    check(
                        len(prefix.splitlines()) == expected_rows
                        and (final / "pins.csv").read_bytes().startswith(prefix),
                        "pin trace prefix",
                    )
                else:
                    check(
                        not log and base + "pins.csv" not in z.namelist(),
                        "second attempt",
                    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--archive", type=Path, required=True, help="extracted original trial commit"
    )
    parser.add_argument(
        "--beacon",
        action="store_true",
        help="also verify the quicknet signature and wrong-round control with py-ecc",
    )
    args = parser.parse_args()
    for key, value in get("../register.json").items():
        check(digest(F / key) == value, "registered input " + key)
    draw = get("draw.json")
    rnd, epoch = schedule(draw["event"])
    check(
        draw["event"]["after"] == "553b47f378776c1ff4546e6d78419ec1e03d54c3"
        and draw["round"] == rnd == 35047661
        and epoch == datetime.fromisoformat(draw["scheduled_utc"]).timestamp(),
        "round",
    )
    check(draw["selection"] == sample(bytes.fromhex(draw["seed"])), "chosen inputs")
    if args.beacon:
        check(verify(draw["event"], draw["mirrors"], ROOT) == draw, "beacon")
        print("Verified quicknet signature and wrong-round control.")
    else:
        print("No signature check. Use --beacon with py-ecc 8.0.0.")
    build = get("../build.json")
    with TemporaryDirectory() as tmp:
        output = Path(tmp)
        files = {f"{r}/{name}" for r in ENGINES for name in ("host.txt", "expect.json")}
        files.update(
            f"{r}/{c}/{name}"
            for r in ENGINES
            for c in CORNERS
            for name in (
                "clock.txt",
                "pins.csv",
                "simulation.log",
                "receipt.json",
                "readback.csv",
            )
        )
        with ZipFile(DIR / "records.zip") as z:
            check(sorted(files) == sorted(z.namelist()), "record list")
            z.extractall(output)
        check_attempts(output, datetime.fromisoformat(draw["scheduled_utc"]))
        print("Verified DALI retry inputs and partial trace prefixes.")
        scores = []
        ordered_edges = []
        for r in ORDER:
            choice = draw["selection"][r]
            records, case = load(r, choice["index"])
            for c in CORNERS:
                inspect_capture(
                    output,
                    r,
                    c,
                    choice,
                    build,
                    datetime.fromisoformat(draw["scheduled_utc"]),
                    args.archive.resolve(),
                )
                path = output / r / c
                result = score(
                    args.archive.resolve(), r, c, choice, path, output / "peer" / r
                )
                rc = json.loads((path / "receipt.json").read_text())
                check(
                    all(rc[k] == v for k, v in result["integrity"].items()),
                    "pin integrity",
                )
                scores.append(result)
                _, events = transitions(path / "pins.csv")
                predicted = forecast_at(records, case, c)
                if [x[1:] for x in events] == [x[:3] for x in predicted]:
                    for (ts, k, pin, b), (_, _, _, lo, m, hi, pc) in zip(
                        events, predicted
                    ):
                        ordered_edges.append(
                            [
                                r,
                                c,
                                ("enable", "data")[k],
                                pin,
                                b,
                                pc,
                                lo,
                                m,
                                hi,
                                ts,
                                ts - m,
                            ]
                        )
                print(
                    r,
                    c,
                    "PASS" if result["passed"] else "MISS",
                    result["timing"].get("changes", "?"),
                )
        check(scores == get("scores.json"), "saved scores")
        with (DIR / "edges.csv").open() as f:
            rows = list(csv.reader(f))[1:]
        check(
            sorted(rows) == sorted([list(map(str, x)) for x in ordered_edges]),
            "edge table",
        )
        print(
            sum(r["passed"] for r in scores),
            "of",
            len(scores),
            "passed;",
            len(rows),
            "paired transitions.",
        )


if __name__ == "__main__":
    main()
