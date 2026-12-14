# SPDX-License-Identifier: Apache-2.0
"""Sum the stored transitions and reconcile five complete sets of instance powers."""

from pathlib import Path
import csv
import json
import lzma

from ..build7.blind.run import digest, require
from ..build7.power import accounting, check
from .reports import CASES, CORNER

HERE = Path(__file__).resolve().parent


def verify(root):
    rec = json.loads((root / "results.json").read_text())
    history = json.loads((check.RESULTS / "record.json").read_text())
    require(
        rec["netlist"] == history["netlist"]
        and rec["registered_window"] == history["windows"]["burst-base"],
        "Build 7 reference",
    )
    require(
        rec["vcd_sha256"]["baseline"] == rec["registered_window"]["activity_sha256"],
        "functional sample",
    )
    counts = rec["counts"]
    raw = (root / "cycles.csv").read_bytes()
    require(digest(raw) == counts["cycles_sha256"], "cycle table")
    rows = [list(map(int, r)) for r in list(csv.reader(raw.decode().splitlines()))[1:]]
    require([r[0] for r in rows] == list(range(640)), "window")
    _, f, fx, t, tx, extra, pairs = map(sum, zip(*rows, strict=True))
    require(
        counts["matched"] == dict(binary=f, unknown=fx)
        and counts["timed"] == dict(binary=t, unknown=tx),
        "transitions",
    )
    require(
        extra == counts["pulse_counts"]["extra_edges"]
        and pairs == counts["two_edge_widths_ps"]["count"],
        "pulse accounting",
    )
    require(rec["control"]["filtered"] == dict(binary=t - extra, unknown=tx), "synthetic sample")
    print(
        f"{f:,} → {t:,} binary transitions. {extra:,} excess transitions in fully known bit cycles."
    )

    power = rec["power"]
    require(
        power["solver"] == accounting.IMAGE
        and power["corner"] == CORNER
        and power["annotated"] == check.PINS,
        "solver",
    )
    data = lzma.decompress((root / "terms.xz").read_bytes())
    mapping = lzma.decompress((check.RESULTS / "groups.xz").read_bytes())
    size = accounting.INSTANCES * accounting.TRIPLE.size
    require(
        len(data) == size * len(CASES) and power["instances"] == accounting.INSTANCES,
        "instance count",
    )
    for i, case in enumerate(CASES):
        item = power["reports"][case]
        packed = data[i * size : (i + 1) * size]
        require(digest(packed) == item["terms_sha256"], "instance terms")
        if case == "baseline":
            require(
                packed == lzma.decompress((check.RESULTS / f"burst-base-{CORNER}.xz").read_bytes()),
                "baseline terms",
            )
        sums = accounting.reconcile(mapping, packed, item["groups_watts"])
        require(all(item[k] == v for k, v in sums.items()), "stable sums")
        print(f"{case:12s} {1000 * item['groups_watts']['Total']['total']:.6f} mW")


if __name__ == "__main__":
    verify(HERE)
