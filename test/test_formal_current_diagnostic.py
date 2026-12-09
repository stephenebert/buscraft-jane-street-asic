"""Exercise source/adaptation controls without invoking a solver."""
import csv
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "current_diagnostic_formal", ROOT / "experiments/formal_current_diagnostic/run.py")
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class PreparationControls(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.output = self.root / "attempt"
        # Preparation records executables but never invokes them.
        self.tools = {name: sys.executable for name in ("yosys", "iverilog", "vvp")}

    def prepare(self):
        return runner.prepare(ROOT, self.output, self.tools)

    def test_exact_adapter_changes_only_and_no_git_required(self):
        self.prepare()
        info = runner.read(self.output / "adaptations.json")
        self.assertEqual(len(info["changes"]), 10)
        self.assertFalse(info["formal_assertions_solver_scripts_mutations_limits_and_witness_stimuli_changed"])
        self.assertFalse((self.output / "original-source/.git").exists())
        runner.check_prepared(self.output)

    def test_changed_actual_rtl_is_rejected_before_preparation(self):
        source = self.root / "changed-source"
        expected = runner.plan()
        files = {**expected["current_rtl_sha256"], **expected["inherited_files_sha256"],
                 **expected["new_files_sha256"]}
        for name in files:
            target = source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            original = ROOT / ("hardware/build3" if name in expected["current_rtl_sha256"] else "") / name
            shutil.copyfile(original, target)
        with (source / "src/flex_core.v").open("a") as stream:
            stream.write("\n// changed source\n")
        with self.assertRaisesRegex(ValueError, "source binding mismatch"):
            runner.prepare(source, self.output, self.tools)
        self.assertFalse(self.output.exists())

    def test_new_output_required(self):
        self.prepare()
        with self.assertRaisesRegex(ValueError, "output must be new"):
            self.prepare()

    def test_weakened_assertion_in_snapshot_rejected(self):
        self.prepare()
        p = self.output / "source/experiments/formal_watchdog/properties.v"
        original = p.read_text()
        self.assertIn("assert(", original)
        p.write_text(original.replace("assert(", "assume(", 1))
        with self.assertRaisesRegex(ValueError, "outside exact identity rewrite"):
            runner.check_prepared(self.output)

    def test_weakened_timeout_in_copied_plan_rejected(self):
        self.prepare()
        p = self.output / "source/experiments/formal_watchdog/plan.json"
        obj = json.loads(p.read_text())
        obj["per_process_timeout_seconds"] += 1
        runner.save(p, obj)
        with self.assertRaisesRegex(ValueError, "non-identity plan change"):
            runner.check_prepared(self.output)

    def test_weakened_abstract_outputs_rejected(self):
        self.prepare()
        p = self.output / "source/experiments/formal_ownership/core_abstract.v"
        old = p.read_text()
        self.assertIn("(* anyseq *)", old)
        p.write_text(old.replace("(* anyseq *)", "(* anyconst *)", 1))
        with self.assertRaisesRegex(ValueError, "outside exact identity rewrite"):
            runner.check_prepared(self.output)

    def test_unbound_plan_rejected(self):
        with patch.object(runner, "PLAN_SHA256", "0" * 64):
            with self.assertRaisesRegex(ValueError, "prospective plan changed"):
                self.prepare()

    def byte_auditor(self):
        self.prepare()
        path = self.output / "source/experiments/formal_current40/byte_checks.py"
        spec = importlib.util.spec_from_file_location("adapted_byte_trace", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        fixture = self.output / "original-source/experiments/formal_current_diagnostic/fixtures/byte-witness-current.csv"
        with fixture.open() as stream:
            rows = list(csv.DictReader(stream))
        return module.audit_witness, fixture, rows

    def corrupted_trace(self, rows):
        path = self.root / "corrupt.csv"
        with path.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        return path

    def test_actual_current_trace_checks_running_and_stopped_fetch(self):
        audit, fixture, rows = self.byte_auditor()
        result = audit(fixture)
        self.assertEqual(result["period_ps"], 25000)
        self.assertEqual(result["countdown_edges"], 256)
        self.assertNotEqual(rows[-1]["instruction"], rows[-2]["instruction"])
        self.assertEqual(rows[-1]["running"], "0")

    def test_corrupt_active_instruction_is_rejected(self):
        audit, _, rows = self.byte_auditor()
        rows[-2]["instruction"] = str(int(rows[-2]["instruction"]) ^ 1)
        with self.assertRaisesRegex(ValueError, "selected instruction differs"):
            audit(self.corrupted_trace(rows))

    def test_corrupt_stopped_instruction_is_rejected(self):
        audit, _, rows = self.byte_auditor()
        rows[-1]["instruction"] = rows[-2]["instruction"]
        with self.assertRaisesRegex(ValueError, "selected instruction differs"):
            audit(self.corrupted_trace(rows))

    def test_coherent_stopped_address_and_instruction_rewrite_is_rejected(self):
        audit, _, rows = self.byte_auditor()
        rows[-1]["program_address"] = rows[-2]["pc"]
        rows[-1]["instruction"] = rows[-2]["instruction"]
        with self.assertRaisesRegex(ValueError, "host program address changed"):
            audit(self.corrupted_trace(rows))

    def test_optimized_python_refuses_to_run_inherited_assertions(self):
        result = subprocess.run(
            [sys.executable, "-O", "-B", str(ROOT / "experiments/formal_current_diagnostic/run.py"),
             "verify", "--output", str(self.output)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("optimization disables inherited assertions", result.stdout)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
