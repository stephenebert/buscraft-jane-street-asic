#!/usr/bin/env python3
"""Apply a hash-guarded diagnostic connectivity repair, not certified signoff."""

import argparse
import difflib
import hashlib
import json
from pathlib import Path


SOURCE_SHA256 = "12b03e309986ed7f079ca9283eb29d6635918f53ddd09c3c82ea232cca739567"
REPLACEMENTS = {
    "connect(cont_drw, nactiv)": "connect(cont_drw, nactiv.not(gatpoly_drw))",
    "connect(cont_drw, pactiv)": "connect(cont_drw, pactiv.not(gatpoly_drw))",
    "connect(nact_fet, cont_drw)": "connect(nact_fet.not(gatpoly_drw), cont_drw)",
    "connect(pact_fet, cont_drw)": "connect(pact_fet.not(gatpoly_drw), cont_drw)",
    "  nwell_nets = nwell_drw.nets": "  netlist.flatten\n  nwell_nets = nwell_drw.nets",
}


def source_edits(run_mode):
    if run_mode not in ("default", "deep", "flat"):
        raise ValueError("Unsupported geometric processing mode")
    edits = dict(REPLACEMENTS)
    if run_mode != "default":
        edits["setup_run_mode($run_mode)"] = (
            "$run_mode = '" + run_mode + "'\nsetup_run_mode($run_mode)")
    return edits


def repaired_source(original, run_mode="default"):
    if hashlib.sha256(original).hexdigest() != SOURCE_SHA256:
        raise ValueError("Deck differs from the pinned source; refusing to patch")
    source = original.decode("utf-8")
    for before, after in source_edits(run_mode).items():
        if source.count(before) != 1:
            raise ValueError("Expected exactly one occurrence: " + before)
        source = source.replace(before, after)
    return source.encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deck", type=Path)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--run-mode", choices=("default", "deep", "flat"), default="default")
    args = parser.parse_args()
    original = args.deck.read_bytes()
    repaired = repaired_source(original, args.run_mode)
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    (args.evidence_dir / "original.drc").write_bytes(original)
    (args.evidence_dir / "candidate.drc").write_bytes(repaired)
    difference = "".join(difflib.unified_diff(
        original.decode().splitlines(keepends=True),
        repaired.decode().splitlines(keepends=True),
        fromfile="original.drc", tofile="candidate.drc"))
    (args.evidence_dir / "connectivity.patch").write_text(difference)
    manifest = {
        "status": "Diagnostic candidate, not an upstream or certified signoff deck",
        "original_sha256": SOURCE_SHA256,
        "candidate_sha256": hashlib.sha256(repaired).hexdigest(),
        "source_edits": source_edits(args.run_mode),
        "geometric_run_mode": args.run_mode,
        "scope": "Four active/contact gate cuts and extracted-netlist flattening before net annotation; geometry rule variables unchanged",
    }
    (args.evidence_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    args.deck.write_bytes(repaired)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
