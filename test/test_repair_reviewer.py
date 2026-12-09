"""Acceptance-wrapper rejection tests; synthetic fixtures are not RTL evidence."""
import copy
import hashlib
import json
import shutil
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experiments.transaction_lifetime import reviewer, reviewer_audit as audit, viewer


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


class RepairReviewerTests(unittest.TestCase):
    def fixture(self, mutate=None):
        with tempfile.TemporaryDirectory(prefix="repair-reviewer-unit-") as folder:
            root = Path(folder).resolve()
            sources = {"experiments/transaction_lifetime/viewer.py": audit.sha(Path(viewer.__file__))}
            stages = {}
            for stage, count in (("qualification", 112), ("lifetime", 24), ("native", 84)):
                path = root / stage
                path.mkdir()
                stages[stage] = dict(status="passed", passed_cases=count, failed_cases=0, source_sha256=sources,
                    latency_ps_range=[1, 2], cases=[dict(synthetic=True)], program_words={"mcp": 64, "changed": 57})
                save(path / "runtime-binding.json", dict(image_id="sha256:" + "a" * 64, config_sha256="b" * 64,
                     output_container_path="/work/build/reviewer-output/result/trigger-repair/" + stage))
                save(path / "firmware.json", {"mcp": {"engines": [{"words": [0] * 64}]}})
            stages["native"].update(decoded_register_reads=336, results=[dict(synthetic=True)],
                actual_native_edge_phase_residues_ps={"0": [2], "25000": [25002]})
            for stage, result in stages.items():
                save(root / stage / "audit.json", result)
            payload = dict(program_sha256="c" * 64, cases=[])
            (root / "index.html").write_text(viewer.render(payload))
            encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).replace("<", "\\u003c")
            receipt = dict(schema="release-trigger-repair-viewer-v1", qualification_cases=112, lifetime_cases=24,
                native_cases=84, html_sha256=audit.sha(root / "index.html"),
                evidence_sha256=hashlib.sha256(encoded.encode()).hexdigest(),
                generator_sha256=sources["experiments/transaction_lifetime/viewer.py"])
            save(root / "viewer.json", receipt)
            state = dict(stages=stages, receipt=receipt, payload=payload)
            if mutate:
                mutate(root, state)
            with patch.object(audit, "audit_wire", side_effect=lambda directory, stage: stages[stage]) as wire, \
                 patch.object(audit, "audit_native", return_value=stages["native"]) as native, \
                 patch.object(viewer, "load_evidence", return_value=payload):
                result = audit.audit_release(root)
                self.assertEqual(wire.call_count, 2)
                native.assert_called_once_with(root / "native", stages["qualification"])
                save(root / "report.json", result)
                self.assertEqual(audit.audit_release(root), result)
                return result

    def test_complete_fixture_and_report_round_trip(self):
        result = self.fixture()
        self.assertEqual((result["qualification_cases"], result["lifetime_cases"], result["native_cases"],
                          result["firmware_words"]), (112, 24, 84, 64))
        self.assertIn("index.html", result["artifact_sha256"])
        self.assertNotIn("report.json", result["artifact_sha256"])

    def test_saved_audits_must_equal_fresh_observers(self):
        for stage in ("qualification", "lifetime", "native"):
            def mutate(root, state):
                value = copy.deepcopy(state["stages"][stage]); value["forged"] = True
                save(root / stage / "audit.json", value)
            with self.subTest(stage=stage), self.assertRaisesRegex(ValueError, "differs from fresh raw"):
                self.fixture(mutate)

    def test_all_case_counts_and_passes_are_required(self):
        for stage in ("qualification", "lifetime", "native"):
            def mutate(root, state):
                state["stages"][stage]["passed_cases"] -= 1
                save(root / stage / "audit.json", state["stages"][stage])
            with self.subTest(stage=stage), self.assertRaisesRegex(ValueError, "full repair matrices"):
                self.fixture(mutate)

    def test_native_read_and_phase_coverage(self):
        for key, value in (("decoded_register_reads", 335),
                           ("actual_native_edge_phase_residues_ps", {"0": [2], "25000": [2]})):
            def mutate(root, state):
                state["stages"]["native"][key] = value
                save(root / "native/audit.json", state["stages"]["native"])
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "read coverage or actual phases"):
                self.fixture(mutate)

    def test_lifetime_must_use_qualified_image(self):
        def mutate(root, state):
            save(root / "lifetime/firmware.json", {"mcp": {"engines": [{"words": [0] * 61}]}})
        with self.assertRaisesRegex(ValueError, "lifetime firmware differs"):
            self.fixture(mutate)

    def test_stage_runtime_and_source_substitution(self):
        for defect in ("runtime", "sources"):
            def mutate(root, state):
                if defect == "runtime":
                    value = audit.read(root / "native/runtime-binding.json"); value["image_id"] = "sha256:wrong"
                    save(root / "native/runtime-binding.json", value)
                else:
                    state["stages"]["lifetime"]["source_sha256"] = {"forged": "d" * 64}
                    save(root / "lifetime/audit.json", state["stages"]["lifetime"])
            with self.subTest(defect=defect), self.assertRaisesRegex(ValueError, "stage (runtimes|source manifests) differ"):
                self.fixture(mutate)

    def test_viewer_forgery_rejected_even_with_refreshed_hash(self):
        def mutate(root, state):
            (root / "index.html").write_text(viewer.render(dict(state["payload"], invented=True)))
            state["receipt"]["html_sha256"] = audit.sha(root / "index.html")
            save(root / "viewer.json", state["receipt"])
        with self.assertRaisesRegex(ValueError, "viewer differs"):
            self.fixture(mutate)

    def test_every_receipt_binding_is_required(self):
        for key in ("html_sha256", "evidence_sha256", "generator_sha256", "qualification_cases", "lifetime_cases", "native_cases"):
            def mutate(root, state):
                state["receipt"][key] = "wrong"
                save(root / "viewer.json", state["receipt"])
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "viewer receipt changed"):
                self.fixture(mutate)

    def test_report_cannot_self_certify(self):
        def mutate(root, state):
            save(root / "report.json", dict(schema="release-trigger-repair-v1", status="passed"))
        with self.assertRaisesRegex(ValueError, "release report differs"):
            self.fixture(mutate)

    def test_inventory_rejects_symlinks_and_escaping_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); (root / "record").write_text("raw")
            (root / "alias").symlink_to(root / "record")
            with self.assertRaisesRegex(ValueError, "symlink"):
                audit.inventory(root)
            with self.assertRaisesRegex(ValueError, "unsafe evidence"):
                audit.contained(root, "../record")

    def test_runner_and_auditor_inventory_and_compiler_contract_match(self):
        self.assertEqual(reviewer.INPUTS, audit.SOURCE_PATHS)
        self.assertEqual(reviewer.COMPILER_CODE, audit.COMPILER_CODE)
        self.assertEqual(audit.sha(reviewer.ROOT / "experiments/transaction_lifetime/program.py"), audit.repair.CANDIDATE)

    def test_frozen_compiler_stimulus_and_bench_digests(self):
        # Static generation only: no simulator or prior build evidence.
        from experiments.transaction_lifetime.program import firmware
        robust = audit.read(reviewer.ROOT / "experiments/robust_trigger/plan.json")
        lifetime = audit.read(reviewer.ROOT / "experiments/transaction_lifetime/plan.json")
        for stage in ("qualification", "lifetime"):
            recipes = robust["recipes"] if stage == "qualification" else [lifetime["scope"]["recipe"]]
            programs = {r["id"]: dict(engines=[dict(words=firmware(r).words)], bits_per_word=16) for r in recipes}
            for program in programs.values():
                program["program_sha256"] = reviewer.program_hash(program)
            by_id = {r["id"]: r for r in recipes}
            stimuli = ([reviewer.generate(s, by_id[s["recipe"]]) for s in reviewer.cases(robust)]
                       if stage == "qualification" else reviewer.original.lifetime_stimuli(robust, lifetime))
            for key, value in (("firmware", programs), ("stimuli", stimuli)):
                raw = (json.dumps(value, indent=2) + "\n").encode()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), audit.FROZEN[stage][key])
            self.assertEqual(hashlib.sha256(reviewer.make_bench("ours", stimuli, programs).encode()).hexdigest(),
                             audit.FROZEN[stage]["bench"])

    def test_snapshot_inventory_and_source_drift_rejected(self):
        with tempfile.TemporaryDirectory(prefix="repair-snapshot-unit-") as folder:
            aggregate = Path(folder).resolve()
            image_id = "sha256:" + "a" * 64
            save(aggregate / "container-image.json", [dict(Id=image_id, Architecture="arm64", Os="linux", Created="unit")])
            save(aggregate / "container-config.json", [dict(Image=image_id,
                HostConfig=dict(NetworkMode="none", ReadonlyRootfs=True), Mounts=[dict(Destination="/work", RW=False)])])
            root = aggregate / "qualification"
            # This acceptance wrapper describes the retained single-engine run.
            # Supply its exact helper version instead of relabelling new helpers.
            frozen = aggregate / 'historical-source'
            for name in audit.SOURCE_PATHS:
                dest = frozen/name; dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(audit.ROOT/name, dest)
            helper = 'tools/protocol_program.py'
            shutil.copyfile(audit.ROOT/'results/retained-index-sources'/helper, frozen/helper)
            self.assertEqual(audit.sha(frozen/helper), audit.CURRENT[helper])
            with patch.object(reviewer, 'ROOT', frozen):
                reviewer.prepare(root, "qualification", aggregate)
            with patch.object(audit, 'ROOT', frozen), patch.object(audit, "runtime", return_value=(str(root), dict(Id=image_id))):
                binding = audit.candidate_binding(root)[0]
                self.assertEqual(set(binding["manifest"]), set(audit.SOURCE_PATHS))
                self.assertFalse(binding["historical_execution_is_current"])
                self.assertFalse(binding["original_source_preserved"])
                self.assertEqual(binding['helper_source_commit'], audit.CURRENT_COMMIT)
                self.assertEqual(set(binding['helper_sha256']),
                    {'tools/protocol_program.py', 'tools/uart_program.py', 'tools/hardware_profile.py'})
                (root / "source/src/project.v").write_text("changed")
                with self.assertRaisesRegex(ValueError, "source snapshot or current source changed"):
                    audit.candidate_binding(root)


if __name__ == "__main__":
    unittest.main()
