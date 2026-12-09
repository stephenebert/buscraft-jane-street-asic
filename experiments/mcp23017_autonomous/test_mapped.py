#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise mapped-run input guards without changing evidence or simulating."""
import argparse
import copy
import json
from pathlib import Path
import shutil
from types import SimpleNamespace

from mapped import ROOT, PDK_SHA, PDK_LICENSE_SHA, digest, prepare, run, save, write_notices


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.parent != ROOT / "build" or not output.name.startswith("mcp-autonomous-mapped-guards-"):
        parser.error("Use a new build/mcp-autonomous-mapped-guards-* directory")
    output.mkdir(exist_ok=False)
    baseline = SimpleNamespace(
        rtl_reference=ROOT / "build/mcp-autonomous-rtl-01",
        netlist=ROOT / "build/hosted-ci-retry-20261001/gds/GDS_logs/runs/wokwi/final/nl/tt_um_stephen_ebert_protocol.nl.v",
        pdk_root=ROOT / "build/physical-closure-tools/pdk",
        physical_reference=ROOT / "results/hosted_ci_retry_20261001.json",
        source_cache=ROOT / "build/application-search-20261002",
        output=output,
    )
    results = []

    def reject(name, candidate, operation, reason):
        try:
            operation(candidate)
        except (ValueError, FileNotFoundError) as error:
            actual = str(error)
            assert reason in actual, (name, actual)
            results.append(dict(name=name, rejected=True, reason=actual))
        else:
            raise AssertionError("Guard accepted corrupt input: " + name)

    candidate = copy.copy(baseline)
    candidate.netlist = ROOT / "src/project.v"
    reject("behavioral_rtl_substitution", candidate, prepare, "exact audited final netlist")
    candidate = copy.copy(baseline)
    candidate.pdk_root = output / "missing-pdk"
    reject("missing_pdk_model", candidate, prepare, "No such file")
    candidate = copy.copy(baseline)
    wrong = json.loads(baseline.physical_reference.read_text())
    wrong["tested_commit"] = "0" * 40
    candidate.physical_reference = output / "wrong-physical-reference.json"
    save(candidate.physical_reference, wrong)
    reject("wrong_physical_source", candidate, prepare, "Wrong physical flow reference")
    candidate = copy.copy(baseline)
    candidate.rtl_reference = output / "corrupt-rtl-reference"
    # The tested mutation is made only to this private copy.
    shutil.copytree(baseline.rtl_reference, candidate.rtl_reference)
    observations = candidate.rtl_reference / "observations.json"
    observations.write_bytes(observations.read_bytes() + b" ")
    reject("changed_rtl_observations", candidate, prepare, "RTL reference artifact changed: observations.json")
    reject("existing_output", baseline, run, "Output directory already exists")
    packaged = output / "prepared-output"
    (packaged / "compiled").mkdir(parents=True)
    for relative in PDK_SHA:
        source = baseline.pdk_root / "ihp-sg13cmos5l/libs.ref" / relative
        (packaged / "compiled" / source.name).write_bytes(source.read_bytes())
    record = write_notices(packaged, baseline.pdk_root)
    assert digest(packaged / record["path"]) == record["sha256"]
    notice_manifest = json.loads((packaged / record["path"]).read_text())
    assert len(notice_manifest["models"]) == 3
    assert all(digest(packaged / name) == data["sha256"]
               for name, data in notice_manifest["models"].items())
    assert all(digest(packaged / name) == value
               for name, value in notice_manifest["files"].items())
    assert digest(packaged / "redistribution-notices/LICENSE.Apache-2.0") == PDK_LICENSE_SHA
    assert (packaged / "redistribution-notices/LICENSE.Apache-2.0").read_bytes() == (
        baseline.pdk_root / "LICENSE").read_bytes()
    bad_license = output / "corrupt-pdk-license"
    bad_license.mkdir()
    (bad_license / "LICENSE").write_text("incomplete license\n")
    candidate = copy.copy(baseline)
    candidate.pdk_root = bad_license
    reject("changed_full_license", candidate,
           lambda c: write_notices(output / "not-created", c.pdk_root), "PDK license identity changed")
    assert not (output / "not-created").exists()
    report = dict(schema="mcp23017-autonomous-mapped-input-guards-v1", passed=True,
                  simulations_executed=0, guards=results,
                  packaging_checks=dict(full_license_byte_identical=True,
                      three_cell_models_source_bound=True, attribution_and_license_hash_bound=True,
                      invalid_license_rejected_before_writing=True),
                  notice_manifest=record)
    save(output / "report.json", report)
    print(json.dumps(dict(passed=True, guards=len(results), simulations_executed=0)))


if __name__ == "__main__":
    main()
