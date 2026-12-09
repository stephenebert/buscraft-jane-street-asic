#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Evidence-to-presentation tests against a complete corrected native run.

python3 experiments/robust_trigger/test_viewer.py --run RUN --audit AUDIT
The source run stays read-only; negative controls use an isolated copy.
"""
import argparse
import importlib.util
import json
import re
import shutil
import tempfile
from pathlib import Path

MODULE = Path(__file__).with_name("viewer.py")
spec = importlib.util.spec_from_file_location("robust_viewer_under_test", MODULE)
viewer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(viewer)


def test(run, audit):
    checks = []
    with tempfile.TemporaryDirectory(prefix="robust-viewer-check-") as scratch:
        root = Path(scratch).resolve() / "run"
        shutil.copytree(run, root, ignore=shutil.ignore_patterns("sim_build", "index.html", "viewer.json", "audit.json"))
        shutil.copyfile(audit, root / "audit.json")
        payload = viewer.load_evidence(root)
        original = json.loads((root / "observations.json").read_bytes())
        assert len(payload["cases"]) == 84
        for display, source in zip(payload["cases"], original):
            assert display["id"] == source["spec"]["id"]
            assert display["outcome"] == source["native_final"]
            assert display["handoff"] == (source["handoff_ps"] - source["armed_ps"]) / 1000
            assert display["rows"] == [[(r["t_ps"] - source["armed_ps"]) / 1000, r["scl"], r["sda"], r["event"], r["irq_n"], r["peer_connected"]] for r in source["pin_rows"]]
            trigger = [m for m in display["markers"] if m["kind"] == "event"]
            assert len(trigger) == 1 and trigger[0]["t"] > display["handoff"]
        checks.append("all_84_outcomes_and_all_plotted_rows_exactly_match_recorded_evidence")
        assert sum(len(c["rows"]) for c in payload["cases"]) == 38940
        checks.append("all_38940_public_rows_retained")

        def rejects(path, change, expected):
            before = path.read_bytes()
            try:
                path.write_bytes(change(before))
                try:
                    viewer.load_evidence(root)
                except (ValueError, FileNotFoundError) as error:
                    assert expected in str(error), str(error)
                else:
                    raise AssertionError("Corrupted evidence accepted: " + str(path))
            finally:
                path.write_bytes(before)

        rejects(root / "observations.json", lambda b: b + b" ", "Evidence hash mismatch")
        checks.append("changed_observation_bytes_rejected")
        rejects(root / "native/old/LICENSE.GPL-2.0", lambda b: b + b" ", "Evidence hash mismatch")
        checks.append("changed_gpl_source_package_rejected")
        rejects(root / "source/src/project.v", lambda b: b + b" ", "Evidence hash mismatch")
        checks.append("changed_executed_rtl_snapshot_rejected")
        rejects(root / "audit.json", lambda b: json.dumps({**json.loads(b), "schema": "robust-trigger-native-independent-audit-v1"}).encode(), "corrected passing")
        checks.append("uncorrected_or_unknown_audit_schema_rejected")
        rejects(root / "audit.json", lambda b: json.dumps({**json.loads(b), "failed_cases": 1}).encode(), "corrected passing")
        checks.append("nonpassing_audit_rejected")
        audit_original = (root / "audit.json").read_bytes()
        obs_original = (root / "observations.json").read_bytes()
        try:
            altered = json.loads(obs_original)
            altered[1] = altered[0]
            obs_new = json.dumps(altered).encode()
            (root / "observations.json").write_bytes(obs_new)
            a = json.loads(audit_original)
            a["artifact_sha256"]["observations.json"] = viewer.sha(obs_new)
            (root / "audit.json").write_text(json.dumps(a))
            try:
                viewer.load_evidence(root)
            except ValueError as error:
                assert "Duplicate observed matrix case" in str(error)
            else:
                raise AssertionError("Duplicate matrix case accepted")
        finally:
            (root / "audit.json").write_bytes(audit_original)
            (root / "observations.json").write_bytes(obs_original)
        checks.append("duplicate_case_rejected_even_with_matching_artifact_digest")
        receipt = viewer.generate(root)
        html = (root / "index.html").read_text()
        embedded = re.search(r'<script type="application/json" id="evidence-data">(.*?)</script>', html, re.S).group(1)
        assert "<" not in embedded
        assert json.loads(embedded) == payload
        assert viewer.sha(embedded.encode()) == receipt["embedded_evidence_sha256"]
        assert viewer.sha((root / "index.html").read_bytes()) == receipt["html_sha256"]
        checks.append("embedded_evidence_is_exact_script_safe_and_hash_bound")
        hrefs = re.findall(r'href="([^"]+)"', html)
        for href in hrefs:
            assert not href.startswith(("http:", "https:", "/"))
            assert (root / href).resolve().is_relative_to(root)
            assert (root / href).is_file(), href
        checks.append("all_evidence_and_license_links_local_and_present")
        try:
            viewer.generate(root)
        except FileExistsError:
            pass
        else:
            raise AssertionError("Existing viewer overwritten")
        checks.append("existing_viewer_outputs_preserved")
        return dict(status="passed", checks=checks, check_count=len(checks), cases=84,
                    plotted_rows=receipt["plotted_pin_rows"], local_links=len(hrefs),
                    original_observations_sha256=viewer.sha(obs_original),
                    original_audit_sha256=viewer.sha(audit_original),
                    test_source_sha256=viewer.sha(Path(__file__).read_bytes()),
                    generator_sha256=viewer.sha(MODULE.read_bytes()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--audit", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = test(args.run, args.audit)
    encoded = json.dumps(result, indent=2) + "\n"
    if args.output:
        with args.output.open("x") as stream:
            stream.write(encoded)
    print(encoded, end="")


if __name__ == "__main__":
    main()
