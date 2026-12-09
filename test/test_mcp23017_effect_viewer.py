"""Viewer validation with synthetic file-format fixtures, never hardware results."""

import copy
from html.parser import HTMLParser
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from urllib.parse import unquote, urlsplit


SOURCE = Path(__file__).resolve().parents[1] / "demo/mcp23017-effect/build_page.py"
SPEC = importlib.util.spec_from_file_location("mcp_effect_viewer", SOURCE)
viewer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(viewer)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.append(dict(attrs)["href"])


class ViewerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.experiment = self.root / "synthetic-experiment"
        self.audit_path = self.root / "synthetic-audit.json"
        self.rows = []
        specs = viewer.expected_specs()
        for spec in specs:
            event = spec["event"] == "event"
            stale = spec.get("control") == "stale"
            clear = event and spec["selected"] == "read_clears_irq" and not stale
            candidates = [[name, dict(response=1, irq_before=True, irq_after=not consumes,
                consumed_event=1 if consumes else None, boundary=dict(register=16,
                byte_index=0, edge="falling", kind="last_data_bit"))]
                for name, consumes in (("read_clears_irq", True), ("nonclearing_mock", False))]
            proposal = dict(identifier=1, cycle=100, candidates=candidates)
            response = dict(proposal=proposal, data_divergent=False,
                            effect_divergent=event and spec["mode"] == "paired")
            effect = copy.deepcopy(dict(candidates)[spec["selected"]])
            if not event:
                effect.update(response=0, irq_before=False, irq_after=False, consumed_event=None)
            grant = dict(identifier=2, cycle=100+spec["delay"], expires_at=4196,
                         personality=spec["selected"], effect=effect)
            commit_cycle = grant["cycle"] + 1800
            if not stale:
                response.update(grant=grant, launch_cycle=grant["cycle"]+16)
            delivered = int(event and not (spec["driver"] == "old" and spec["dump"] == "dump"
                                           and spec["selected"] == "read_clears_irq"))
            final = None if stale else dict(variant=spec["driver"], delivered=delivered,
                irq_pending=int(event and spec["selected"] == "nonclearing_mock"),
                lock_held=[0, 0, 0], lock_acquisitions=[1, 2, 3], lock_releases=[1, 2, 3])
            trace = dict(native_final=final, wire_violations=[], responses=[response],
                transfers=[dict(request=dict(phase="dump" if spec["driver"] == "old"
                    and spec["dump"] == "dump" else "handler"))],
                effect_edges=[dict(cycle=commit_cycle, effect=effect, grant=grant)] if not stale else [],
                irq_edges=[dict(cycle=commit_cycle+9, level=1)] if clear else [],
                pin_changes=[dict(cycle=0, resolved=15)] + ([dict(cycle=1, resolved=11)] if event else [])
                    + ([dict(cycle=commit_cycle+9, resolved=15)] if clear else []),
                model_history=[dict(cycle=600, generation=2, level=0), dict(cycle=610, generation=3, level=1)] if stale else [],
                native_ipc=[dict(cycle=commit_cycle+500, direction="request", payload=dict(kind="summary"))] if final else [])
            name = "traces/" + spec["id"] + ".json"
            write(self.experiment / name, trace)
            self.rows.append(dict(spec=spec, final=final, trace=name, failure=None, expected_rejection=stale))
        source = self.experiment / "source/tools/check_mcp23017_effect.py"
        source.parent.mkdir(parents=True)
        source.write_text("# Synthetic fixture only; not executed and not a hardware result.\n")
        self.inputs = {"tools/check_mcp23017_effect.py": viewer.digest(source)}
        write(self.experiment / "source_hashes.json", self.inputs)
        write(self.experiment / "plan.json", dict(cases=specs))
        self.report = dict(schema="mcp23017-public-effect-v1", status="passed", cases=self.rows,
            comparative_advantage_established=False, checks=[dict(passed=True)],
            firmware=dict(word_count=63, words=[0]*63), input_sha256=self.inputs,
            plan_sha256=viewer.digest(self.experiment / "plan.json"), artifacts={})
        self.audit = dict(schema="mcp23017-receipt-adversarial-audit-v1", status="passed",
            originals_unchanged=True, positive_checks=[dict(passed=True)],
            mutations=[dict(name="synthetic_"+str(i), rejected=True) for i in range(16)],
            code_sha256={"tools/audit_mcp23017_effect.py": viewer.AUDITOR_SHA256,
                         "tools/check_mcp23017_effect.py": self.inputs["tools/check_mcp23017_effect.py"]})
        self.refresh()

    def refresh(self):
        write(self.experiment / "observations.json", self.rows)
        self.report["artifacts"] = {str(p.relative_to(self.experiment)): viewer.digest(p)
            for p in self.experiment.rglob("*") if p.is_file() and p.name != "report.json"}
        write(self.experiment / "report.json", self.report)
        paths = ["report.json", "observations.json"] + [r["trace"] for r in self.rows]
        self.audit["original_sha256"] = {"/historical/author/experiment/"+p:
                                         viewer.digest(self.experiment / p) for p in paths}
        write(self.audit_path, self.audit)

    def validate(self):
        return viewer.validate(self.experiment, self.audit_path)

    def test_complete_portable_viewer_and_evidence_links(self):
        moved = self.root / "portable-copy"
        shutil.copytree(self.experiment, moved)
        output = self.root / "reviewer/index.html"
        result = viewer.build(moved, self.audit_path, output)
        self.assertEqual(result["cases"], 17)
        document = output.read_text()
        parser = Links()
        parser.feed(document)
        self.assertEqual(len(parser.links), 19)
        for href in parser.links:
            self.assertEqual(urlsplit(href).scheme, "")
            self.assertTrue((output.parent / unquote(href)).is_file(), href)
        self.assertIn("No current bitstream or physical pin assignment is implied", document)
        self.assertIn('id="bench-play"', document)
        self.assertIn("setInterval", document)
        self.assertIn("min-width:640px", document)
        self.assertIn("Scroll the bench diagram sideways", document)
        self.assertIn(".bench.playing.streaming .flow", document)
        self.assertNotIn("fetch(", document)
        payload = document.split('<script id="bench-data" type="application/json">')[1].split("</script>")[0]
        episodes = json.loads(payload)
        self.assertEqual(len(episodes), 4)
        self.assertEqual(episodes[0]["steps"][-1]["notifications"], 0)
        self.assertEqual(episodes[1]["steps"][-1]["notifications"], 1)
        self.assertEqual(episodes[2]["steps"][-1]["notifications"], 1)
        self.assertEqual(episodes[2]["steps"][-1]["irq"], 0)
        self.assertEqual(episodes[3]["steps"][-1]["state"], "rejected")

    def test_corrupt_artifact_rejected(self):
        (self.experiment / self.rows[0]["trace"]).write_text("{}")
        with self.assertRaisesRegex(ValueError, "Artifact hash mismatch"):
            self.validate()

    def test_partial_workload_rejected(self):
        self.rows.pop()
        self.refresh()
        with self.assertRaisesRegex(ValueError, "17-case workload"):
            self.validate()

    def test_failed_audit_rejected(self):
        self.audit["positive_checks"][0]["passed"] = False
        self.refresh()
        with self.assertRaisesRegex(ValueError, "audit contains failed"):
            self.validate()

    def test_different_same_byte_candidate_rejected_even_with_matching_hashes(self):
        row = self.rows[1]
        path = self.experiment / row["trace"]
        trace = viewer.read(path)
        trace["responses"][0]["proposal"]["candidates"][1][1]["response"] = 2
        write(path, trace)
        self.refresh()
        with self.assertRaisesRegex(ValueError, "Same-byte interrupt-effect"):
            self.validate()

    def test_stale_launch_rejected_even_with_matching_hashes(self):
        path = self.experiment / self.rows[-1]["trace"]
        trace = viewer.read(path)
        trace["responses"][-1]["launch_cycle"] = 999
        write(path, trace)
        self.refresh()
        with self.assertRaisesRegex(ValueError, "Stale proposal"):
            self.validate()

    def test_bad_latency_rejected_even_with_matching_hashes(self):
        path = self.experiment / self.rows[0]["trace"]
        trace = viewer.read(path)
        trace["irq_edges"][0]["cycle"] += 4
        write(path, trace)
        self.refresh()
        with self.assertRaisesRegex(ValueError, "nine-cycle"):
            self.validate()

    def test_audit_wrong_experiment_rejected(self):
        key = next(k for k in self.audit["original_sha256"] if k.endswith("report.json"))
        self.audit["original_sha256"][key] = "0"*64
        write(self.audit_path, self.audit)
        with self.assertRaisesRegex(ValueError, "Audit evidence mismatch"):
            self.validate()

    def test_missing_hash_coverage_rejected(self):
        self.report["artifacts"].pop(self.rows[0]["trace"])
        write(self.experiment / "report.json", self.report)
        with self.assertRaisesRegex(ValueError, "Missing evidence hash coverage"):
            self.validate()

    def test_existing_html_preserved(self):
        output = self.root / "index.html"
        output.write_text("keep me")
        with self.assertRaisesRegex(ValueError, "already exists"):
            viewer.build(self.experiment, self.audit_path, output)
        self.assertEqual(output.read_text(), "keep me")


if __name__ == "__main__":
    unittest.main()
