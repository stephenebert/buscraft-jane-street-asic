# SPDX-License-Identifier: Apache-2.0
"""Focused evidence-boundary rejection tests; fixtures are not RTL evidence."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experiments.recipe_preflight import reviewer, reviewer_audit as audit, viewer
from experiments.transaction_lifetime.program import firmware as repaired
from experiments.robust_trigger.program import firmware as original


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value) + "\n")


class RecipeReviewerTests(unittest.TestCase):
    def runtime_fixture(self, root):
        identity = dict(Id="sha256:" + "a" * 64, Os="linux", Architecture="arm64", Created="synthetic-unit-fixture")
        config = dict(Image=identity["Id"], HostConfig=dict(NetworkMode="none", ReadonlyRootfs=True), Mounts=[
            dict(Destination="/work", Type="bind", RW=False, Source="/source"),
            dict(Destination="/work/build/reviewer-output", Type="bind", RW=True, Source="/output"),
            dict(Destination="/work/build/reviewer-output/source", Type="bind", RW=False, Source="/source")])
        save(root / "image.json", identity)
        save(root / "runtime.json", identity)
        save(root / "container-config.json", [config])
        binding = dict(mode="existing_readonly_reviewer_container", source_container_path="/work",
            output_container_path="/work/build/reviewer-output/result/recipe-preflight", image_id=identity["Id"],
            config_sha256=audit.sha(root / "container-config.json"))
        save(root / "runtime-binding.json", binding)
        return config, binding

    def test_runtime_identity_and_readonly_mounts_required(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config, binding = self.runtime_fixture(root)
            self.assertEqual(audit.runtime(root)[0], binding["output_container_path"])
            for defect in ("network", "rootfs", "source", "nested", "image"):
                bad = copy.deepcopy(config)
                if defect == "network": bad["HostConfig"]["NetworkMode"] = "bridge"
                if defect == "rootfs": bad["HostConfig"]["ReadonlyRootfs"] = False
                if defect == "source": bad["Mounts"][0]["RW"] = True
                if defect == "nested": bad["Mounts"][2]["Source"] = "/other-source"
                if defect == "image": bad["Image"] = "sha256:other"
                save(root / "container-config.json", [bad])
                binding["config_sha256"] = audit.sha(root / "container-config.json")
                save(root / "runtime-binding.json", binding)
                with self.subTest(defect=defect), self.assertRaises(ValueError):
                    audit.runtime(root)

    def fixture(self, root):
        work = "/work/build/reviewer-output/result/recipe-preflight"
        requests, launches, fresh = [], [], {}
        for name in audit.ORDER:
            recipe = audit.RECIPES.get(name, audit.RECIPES["calibration"])
            origin = "compiled" if name in audit.RECIPES else "external_hex"
            status, code = ("rejected", 1) if name in audit.NEGATIVE else ("qualified", 0)
            normalized = dict(recipe, id="user", output_pin=2, output_level=1)
            if name == "wrong_pointer": normalized["pointer"] = 15
            words = (original if name == "original_short_read" else repaired)(normalized).words
            encoded = "".join(f"{word:04x}\n" for word in words)
            packet = root / "runs" / name
            packet.mkdir(parents=True)
            (packet / "candidate.hex").write_text(encoded)
            if status == "qualified": (packet / "qualified.hex").write_text(encoded)
            request = dict(id=name, recipe=recipe, expected_status=status, origin=origin)
            requests.append(request)
            save(root / "requests" / (name + ".json"), recipe)
            command = ["python", "-B", "/work/experiments/recipe_preflight/runner.py", "--recipe",
                work + "/requests/" + name + ".json", "--output", work + "/runs/" + name,
                "--hardware-profile", "legacy-v1", "--engine", "0"]
            if origin == "external_hex":
                leaf = "runs/calibration/candidate.hex" if name == "external_repaired" else "controls/" + name + ".hex"
                candidate = root / leaf
                candidate.parent.mkdir(exist_ok=True)
                candidate.write_text(encoded)
                (packet / "candidate-input.hex").write_text(encoded)
                command += ["--candidate", work + "/" + leaf]
            launches.append(dict(id=name, argv=command, expected_returncode=code, returncode=code))
            report = dict(status=status, cases_total=120, failed_cases=audit.NEGATIVE.get(name, 0),
                passed_cases=120-audit.NEGATIVE.get(name, 0), program_words=len(words),
                candidate_sha256=audit.sha(packet / "candidate.hex"), source_sha256={"unit": "fixture"},
                execution_path=work + "/runs/" + name, cases=[])
            fresh[name] = report
            save(packet / "report.json", report)
            save(packet / "execution.json", dict(synthetic=True))
            save(root / (name + "-launcher.log"), report)
        save(root / "requests.json", requests)
        save(root / "launches.json", launches)
        return work, fresh

    def test_all_packets_are_reaudited_against_external_requests(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            work, fresh = self.fixture(root)
            with patch.object(audit, "audit", side_effect=lambda packet, recipe, hardware_profile, engine: fresh[packet.name]) as oracle:
                result = audit.audit_runs(root, work, {"unit": "fixture"})
            self.assertEqual(len(result), 8)
            self.assertEqual(oracle.call_count, 8)
            for call in oracle.call_args_list:
                packet, recipe, profile, engine = call.args
                self.assertEqual((profile, engine), ("legacy-v1", 0))
                self.assertEqual(recipe, audit.RECIPES.get(packet.name, audit.RECIPES["calibration"]))

    def test_accepted_and_rejected_evidence_boundaries(self):
        for defect in ("issued-bad-hex", "missing-good-hex", "wrong-intent", "wrong-exit", "external-substitution",
                       "saved-verdict", "invalid-run", "wrong-execution", "missing-run"):
            with self.subTest(defect=defect), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                work, fresh = self.fixture(root)
                if defect == "issued-bad-hex": (root / "runs/wrong_pointer/qualified.hex").write_text("0000\n")
                if defect == "missing-good-hex": (root / "runs/T1/qualified.hex").unlink()
                if defect == "wrong-intent": save(root / "requests/T1.json", audit.RECIPES["T2"])
                if defect == "wrong-exit":
                    launches = audit.read(root / "launches.json"); launches[-1]["returncode"] = 0
                    save(root / "launches.json", launches)
                if defect == "external-substitution": (root / "runs/external_repaired/candidate-input.hex").write_text("0000\n")
                if defect == "saved-verdict": save(root / "runs/T2/report.json", dict(fresh["T2"], invented=True))
                if defect == "invalid-run": save(root / "runs/original_short_read/invalid.json", dict(status="invalid"))
                if defect == "wrong-execution":
                    fresh["T3"]["execution_path"] = work + "/runs/T4"
                    save(root / "runs/T3/report.json", fresh["T3"])
                    save(root / "T3-launcher.log", fresh["T3"])
                if defect == "missing-run": (root / "runs/T4").rename(root / "missing")
                with patch.object(audit, "audit", side_effect=lambda packet, recipe, hardware_profile, engine: fresh[packet.name]), self.assertRaises(ValueError):
                    audit.audit_runs(root, work, {"unit": "fixture"})

    def test_frozen_packet_and_adapter_inputs_are_not_silently_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            # The historical packet binds the original assembler, not today's
            # stricter one. This byte-exact fixture came from the retained JTAG
            # source snapshot; its fixed digest is checked by source_binding.
            import shutil
            manifest = {}
            for name in audit.SOURCE_NAMES:
                destination = root / "source" / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                source = (Path(__file__).parent / "fixtures/protocol_program_c464e838.py.txt"
                          if name == "tools/protocol_program.py" else audit.ROOT / name)
                shutil.copyfile(source, destination)
                manifest[name] = audit.sha(destination)
            save(root / "source-manifest.json", manifest)
            with patch.object(audit, "ROOT", root / "source"):
                self.assertEqual(audit.source_binding(root), manifest)
                (root / "source/experiments/recipe_preflight/adaptation_tasks.json").write_text("{}\n")
                with self.assertRaisesRegex(ValueError, "chapter source differs"):
                    audit.source_binding(root)

    def test_current_assembler_cannot_replace_the_frozen_checker(self):
        import shutil
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest = {}
            for name in audit.SOURCE_NAMES:
                destination = root / "source" / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(audit.ROOT / name, destination)
                manifest[name] = audit.sha(destination)
            save(root / "source-manifest.json", manifest)
            with self.assertRaisesRegex(ValueError, "frozen checker source differs: tools/protocol_program.py"):
                audit.source_binding(root)

    def test_viewer_embedded_data_cannot_close_script(self):
        page = viewer.render(dict(hardware_profile="flex-v2", engine=0, marker="</script><script>invented()</script>"))
        self.assertNotIn("<script>invented()", page)
        self.assertIn("\\u003c/script>", page)
        self.assertIn("historical interface trial tied", page)


if __name__ == "__main__":
    unittest.main()
