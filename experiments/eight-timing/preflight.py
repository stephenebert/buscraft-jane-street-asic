# SPDX-License-Identifier: Apache-2.0
"""Check all numeric forecasts without starting the DUT."""

from pathlib import Path
import argparse
import tempfile
from forecast import CORNERS, ENGINES, N, check, host, receiver, forecast_at
from gen import inputs
from score import bind, compare


def main(archive):
    for role, eng in ENGINES.items():
        total = 0
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            for index in range(N):
                _, plan, rec, case = bind(
                    archive, role, dict(index=index, engine=eng), d
                )
                points = host(d / "host.txt")
                total += len(case["edges"])
                for corner in CORNERS:
                    pred = forecast_at(rec, case, corner)
                    events = [[row[4], *row[:3]] for row in pred]
                    # Earliest external launch is the longest return relative to that launch.
                    stats = compare(
                        role,
                        corner,
                        rec,
                        case,
                        points,
                        plan["metadata"],
                        case["initial"],
                        events,
                        17952,
                    )
                    check(
                        not stats["outside_window"]
                        and not any(v["late"] for v in stats["landmarks"].values()),
                        (role, index, corner, stats),
                    )
                    for delay in (17952, 22047):
                        grade = inputs.grade(
                            archive,
                            role,
                            d,
                            receiver(points, case["initial"], events, delay),
                        )
                        check(grade["outcome"] == "pass", (role, index, corner, grade))
        print(role, N, "sessions", total, "changes per corner", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive", type=Path, required=True)
    main(p.parse_args().archive.resolve())
