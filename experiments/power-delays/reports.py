# SPDX-License-Identifier: Apache-2.0
"""Reconcile every instance and keep compact summaries from the pinned solver."""

import json
import lzma

from ..build7.blind.run import NET, digest, require
from ..build7.power import accounting, check, estimate


CASES = ("baseline", "functional", "matched", "timed", "filtered")
CORNER = "typ_1p20V_25C"


def summarize(root, name, instances):
    folder = root / name / CORNER
    require((folder / "report.tcl").read_text() == estimate.tcl(name, CORNER), "OpenSTA script")
    log = (folder / "report.log").read_text()
    head, raw = log.split("INSTANCES\n", 1)
    require(raw.endswith("END_INSTANCES\n"), "truncated instance data")
    groups = check.parse(head)
    names, mapping = instances
    terms = accounting.pack(names, json.loads(raw.removesuffix("END_INSTANCES\n")))
    sums = accounting.reconcile(mapping, terms, groups)
    if name == "baseline":
        reference = check.RESULTS / f"burst-base-{CORNER}.txt"
        require(head == reference.read_text(), "original estimate changed")
        rec = json.loads((check.RESULTS / "record.json").read_text())
        require(
            digest(terms) == rec["accounting"][reference.name]["terms_sha256"],
            "baseline instance terms",
        )
    return terms, dict(
        groups_watts=groups, terms_sha256=digest(terms), log_sha256=digest(log.encode()), **sums
    )


def collect(root):
    instances = accounting.inventory((root / NET).read_text())
    packed = bytearray()
    entries = {}
    for case in CASES:
        terms, entries[case] = summarize(root, case, instances)
        packed.extend(terms)
    (root / "terms.xz").write_bytes(lzma.compress(packed))
    return dict(
        solver=accounting.IMAGE,
        corner=CORNER,
        annotated=check.PINS,
        instances=accounting.INSTANCES,
        reports=entries,
    )
