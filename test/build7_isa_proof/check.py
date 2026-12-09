# SPDX-License-Identifier: Apache-2.0
"""Validate saved evidence and its inputs offline, without rerunning EDA tools."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

from campaign import HERE, ROOT, SEED, GROUPS, SUITES, digest, reference, sites
from prove import CONTROLS
from projection import CONTROLS as PROJECTION_CONTROLS
from survivors import PROFILES


def require(ok, why):
    if not ok:
        raise ValueError(why)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--results", type=Path, default=ROOT / "results/build7/isa_proof")
    folder = cli.parse_args().results
    sources = set()

    def read(name):
        data = json.loads((folder / (name + ".json")).read_text())
        for path, expected in data["sources"].items():
            require((ROOT / path).resolve().is_relative_to(ROOT), "bad source path")
            require(digest(ROOT / path) == expected, "source mismatch: " + path)
            sources.add(path)
        return data

    proof = read("proof")
    campaign = read("campaign")
    contracts = read("survivors")
    supplement = read("supplement")
    projection = read("projection")
    required = set(reference.SOURCES) | {x[2] for x in SUITES} | {"src/imem.vh"}
    required.update(
        str((HERE / p).relative_to(ROOT))
        for p in (
            "contract.vh",
            "step.sv",
            "loader_contract.vh",
            "visible_loader.vh",
            "supplement_tb.sv",
            "prove.py",
            "campaign.py",
            "survivors.py",
            "supplement.py",
            "projection.py",
        )
    )
    require(sources == required, "unexpected source inventory")
    campaign_hash = digest(folder / "campaign.json")
    require(
        contracts["campaign_sha256"] == supplement["campaign_sha256"] == campaign_hash,
        "simulation and contract results refer to different edits",
    )
    require(
        projection["supplement_sha256"] == digest(folder / "supplement.json"),
        "wrong projection input",
    )
    require(
        proof["opcode_groups"]
        == {
            k: dict(decode_witness="SAT", difference="UNSAT")
            for k in "0123456789abcdef"
        },
        "opcode proof",
    )
    require(set(proof["negative_controls"]) == CONTROLS.keys(), "control list")
    for key, (old, new, word) in CONTROLS.items():
        row = proof["negative_controls"][key]
        require(
            (row["before"], row["after"], row["word"], row["difference"])
            == (old, new, word, "SAT"),
            "missing control: " + key,
        )
    require(
        contracts["loader_difference"] == dict.fromkeys(PROFILES, "UNSAT"),
        "loader contract",
    )
    # Cross-check the CRC matrix against the separate Python polynomial model.
    cols = re.findall(
        r"crc_index\[(\d)\]\}\} & 16'h([a-f0-9]+)", (HERE / "step.sv").read_text()
    )
    require(
        [(int(i), int(c, 16)) for i, c in cols]
        == [(i, reference.modbus_crc(0, 1 << i)) for i in range(8)],
        "CRC matrix",
    )
    vectors, expected, _ = reference.generate(SEED, GROUPS)
    require(
        (campaign["seed"], campaign["groups"], campaign["edges"])
        == (SEED, GROUPS, len(expected)),
        "reference configuration",
    )
    require(
        sha256(vectors.encode()).hexdigest() == campaign["vectors_sha256"],
        "reference vectors",
    )
    rows = campaign["mutations"]
    require(len(rows) == len({r["sha256"] for r in rows}) == 298, "mutation inventory")
    edits = list(sites())
    require(len(edits) == len(rows), "edit count")
    for row, (meta, _, _) in zip(rows, edits):
        require(
            all(row[k] == v for k, v in meta.items()), "edit differs: " + meta["id"]
        )
        require(bool(row["detected_by"]) == bool(row["symptom"]), "missing symptom")
    counts = Counter(r["detected_by"] or "survived" for r in rows)
    require(
        counts
        == campaign["counts"]
        == dict(public=157, execution=62, boundaries=3, readback=2, survived=74),
        "original detection counts",
    )
    missed = {r["id"] for r in rows if not r["detected_by"]}
    require(
        contracts["simulated_survivors"] == dict.fromkeys(missed, "SAT"),
        "internal-state difference inventory",
    )
    cases = supplement["cases"]
    require(
        cases.keys() == missed
        and supplement["detected"] == sum(map(bool, cases.values())) == 56,
        "supplement coverage",
    )
    remaining = {k for k, v in cases.items() if not v}
    cores = {"core-002", "core-003"}
    require(
        {k for k in remaining if k.startswith("core-")} == cores, "synchronizer set"
    )
    checks = {
        k: dict.fromkeys(
            ("reset", "one-sample", "two-samples")
            if k in cores
            else ("reset", "step", "outputs"),
            "UNSAT",
        )
        for k in remaining
    }
    require(projection["checks"] == checks, "observable-state checks")
    require(
        projection["negative_controls"]
        == {n: {p: "SAT"} for n, p in PROJECTION_CONTROLS.items()},
        "projection controls",
    )
    print(f"Checked {len(sources)} source hashes, reference vectors and 298 edits.")
    print(
        "Saved results: 16 opcode groups, 4 loader profiles, 8 + 3 sensitivity controls."
    )
    print(
        "Simulation caught 224 initially and 56 in follow-up. 18 limited equivalence checks passed."
    )
    print("Offline evidence check only. No solver or simulator was run.")


if __name__ == "__main__":
    main()
