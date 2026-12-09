"""Presentation contract tests with synthetic fixtures, not application trials."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from demo.judge_walkthrough import build_page as page


def fixture(root):
    mcp, audit_path = root / "mcp23017", root / "mcp23017-audit/audit.json"
    mcp.mkdir()
    audit_path.parent.mkdir()
    (mcp / "report.json").write_text('{"synthetic_unit_fixture":true}\n')
    audit_path.write_text('{"synthetic_unit_fixture":true}\n')
    rows, traces = [], {}
    for driver in ("old", "fixed"):
        final = dict(delivered=int(driver == "fixed"), after_dump_irq=int(driver == "fixed"),
                     irq_pending=0, reads=5 if driver == "old" else 4)
        name = driver + "_read_clears_irq_paired_500"
        candidates = [["read_clears_irq", dict(response=1)], ["nonclearing_mock", dict(response=1)]]
        response = dict(effect_divergent=True, proposal=dict(cycle=100, candidates=candidates),
                        grant=dict(identifier=6, cycle=110), launch_cycle=112)
        traces[name] = dict(responses=[response], effect_edges=[dict(grant=dict(identifier=6), cycle=200)],
                            irq_edges=[dict(level=1, cycle=209)],
                            transfers=[dict(request=dict(phase="dump" if driver == "old" else "handler"))],
                            pin_changes=[dict(cycle=0, resolved=3)])
        rows.append(dict(spec=dict(id=name), trace="traces/" + name + ".json", final=final))
        rows.append(dict(spec=dict(id=driver + "_read_clears_irq_fixed_0"), final=copy.deepcopy(final)))
    rows.append(dict(spec=dict(id="old_nonclearing_mock_paired_500"), final=dict(delivered=1, irq_pending=1)))
    rows.append(dict(spec=dict(id="stale_effect_rejected"), trace="traces/stale.json", final=None))
    traces["stale_effect_rejected"] = dict(responses=[dict(proposal=dict(cycle=100))],
                                         rejection="generation changed", native_final=None)
    return dict(rows=rows, traces=traces, audit_path=audit_path,
                report=dict(checks=[dict(passed=True)], firmware=dict(word_count=63),
                            comparative_advantage_established=False, input_sha256={}),
                audit=dict(mutations=[dict(rejected=True)]))


class WalkthroughTests(unittest.TestCase):
    def test_numbers_and_cycles_are_extracted_from_the_supplied_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            data = fixture(Path(directory))
            evidence = page.extract(data)
            self.assertEqual(evidence["cases"], len(data["rows"]))
            self.assertEqual(evidence["acceptance_checks"], 1)
            self.assertEqual(evidence["selected"]["old"]["proposal_cycle"], 100)
            self.assertEqual(evidence["selected"]["old"]["latency_cycles"], 9)
            self.assertIsNone(evidence["stale"]["final"])
            self.assertFalse(evidence["stale"]["response_launched"])

    def test_comparator_tie_is_checked_before_it_is_claimed(self):
        with tempfile.TemporaryDirectory() as directory:
            data = fixture(Path(directory))
            data["rows"][1]["final"]["delivered"] = 1
            with self.assertRaisesRegex(ValueError, "Ordinary comparator"):
                page.extract(data)

    def test_context_and_stale_launch_changes_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            data = fixture(Path(directory))
            for kind in ("context", "launched", "grant"):
                altered = copy.deepcopy(data)
                if kind == "context":
                    altered["traces"]["fixed_read_clears_irq_paired_500"]["transfers"][0]["request"]["phase"] = "dump"
                else:
                    altered["traces"]["stale_effect_rejected"]["responses"][0]["launch_cycle" if kind == "launched" else "grant"] = 101
                with self.subTest(kind=kind), self.assertRaises(ValueError):
                    page.extract(altered)

    def test_chapters_and_captions_cover_the_complete_108_seconds(self):
        with tempfile.TemporaryDirectory() as directory:
            items = page.chapters(page.extract(fixture(Path(directory))))
            self.assertEqual(items[0]["start"], 0)
            self.assertEqual(items[-1]["end"], 108)
            self.assertTrue(all(a["end"] == b["start"] for a, b in zip(items, items[1:])))
            self.assertIn("00:01:32.000 --> 00:01:48.000", page.captions(items))
            self.assertTrue(all(item["caption"] in page.captions(items) for item in items))

    def test_exact_artifact_reaudit_and_refreshed_hash_corruption(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = fixture(root)
            for leaf in ("index.html", "evidence.json", "captions.vtt", "receipt.json"):
                output = root / (leaf.replace(".", "-") + "-output")
                with patch.object(page, "validate", return_value=data):
                    receipt = page.generate(output, root / "mcp23017")
                    self.assertEqual(page.audit(output, root / "mcp23017"), receipt)
                    if leaf == "receipt.json":
                        receipt["cases"] += 1
                    else:
                        target = output / leaf
                        target.write_bytes(target.read_bytes() + b"\nchanged fixture\n")
                        receipt["artifact_sha256"][leaf] = page.sha(target)
                    (output / "receipt.json").write_text(json.dumps(receipt))
                    with self.subTest(leaf=leaf), self.assertRaisesRegex(ValueError, "differs"):
                        page.audit(output, root / "mcp23017")

    def test_embedded_evidence_cannot_close_its_script_element(self):
        with tempfile.TemporaryDirectory() as directory:
            data = fixture(Path(directory))
            evidence = page.extract(data)
            evidence["stale"]["reason"] = "</script><script>bad</script>"
            doc = page.document(dict(evidence=evidence, chapters=page.chapters(evidence)), [])
            self.assertNotIn("</script><script>bad</script>", doc)
            self.assertIn("\\u003c/script>", doc)

    def test_missing_evidence_produces_no_page(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            with self.assertRaises(FileNotFoundError):
                page.generate(output, Path(directory) / "missing-mcp")
            self.assertFalse(output.exists())

    def test_existing_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            sentinel = output / "keep.txt"
            sentinel.write_text("keep")
            with self.assertRaisesRegex(ValueError, "fresh"):
                page.generate(output, output / "missing-mcp")
            self.assertEqual(sentinel.read_text(), "keep")

    def test_current_source_binding_is_required_even_after_upstream_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root / "src/project.v"
            source.parent.mkdir()
            source.write_text("synthetic source")
            data = dict(report=dict(limits=["Fixed phase 20MHz core and 100cycle controller half-period; analog timing and arbitrary phase untested."],
                                    input_sha256={"src/project.v": page.sha(source)}))
            fake = SimpleNamespace(validate=lambda *args: data)
            spec = SimpleNamespace(loader=SimpleNamespace(exec_module=lambda module: None))
            with patch.object(page, "ROOT", root), \
                 patch.object(page.importlib.util, "spec_from_file_location", return_value=spec), \
                 patch.object(page.importlib.util, "module_from_spec", return_value=fake):
                self.assertEqual(page.validate(root / "mcp"), data)
                source.write_text("changed source")
                with self.assertRaisesRegex(ValueError, "differs from this checkout"):
                    page.validate(root / "mcp")


if __name__ == "__main__":
    unittest.main()
