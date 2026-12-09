# SPDX-License-Identifier: Apache-2.0
"""Boundary checks for the additive portable launcher, without Docker."""
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("recipe_portable", ROOT / "demo/recipe-portable/run.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class PortableBoundaries(unittest.TestCase):
    def test_stopped_docker_explains_recovery_and_preserves_daemon_error(self):
        error = subprocess.CalledProcessError(
            1, ["docker", "version"], stderr="Cannot connect to the Docker daemon")
        with patch.object(M, "checked", side_effect=error):
            with self.assertRaises(ValueError) as raised:
                M.docker_server(["docker", "--host", "unix:///local.sock"])
        message = str(raised.exception)
        for text in ("Docker Desktop", "Server section", "new --output directory",
                     "Cannot connect to the Docker daemon"):
            self.assertIn(text, message)

    def test_unresponsive_docker_reports_readiness_instead_of_qualification(self):
        error = subprocess.TimeoutExpired(["docker", "version"], 30, stderr=b"engine starting")
        with patch.object(M, "checked", side_effect=error):
            with self.assertRaisesRegex(ValueError, "engine starting"):
                M.docker_server(["docker", "--host", "unix:///local.sock"])

    def image(self):
        return dict(Os="linux", Architecture="arm64", Id="sha256:" + "a" * 64,
                    Config=dict(Labels={M.LABEL: "fixed"}))

    def test_wrong_architecture_or_dockerfile_cannot_be_accepted(self):
        for target, digest in (("linux/amd64", "fixed"), ("linux/arm64", "different")):
            with self.subTest(target=target, digest=digest), self.assertRaises(ValueError):
                M.verify_image(self.image(), target, digest)
        self.assertEqual(M.verify_image(self.image(), "linux/arm64", "fixed"), "sha256:" + "a" * 64)

    def test_remote_docker_endpoint_is_rejected(self):
        with patch.dict(os.environ, {"DOCKER_HOST": "ssh://unavailable", "DOCKER_CONTEXT": ""}):
            with self.assertRaisesRegex(ValueError, "local Docker"):
                M.local_docker()

    def evidence(self, directory, status="qualified"):
        evidence = directory / "qualification"
        evidence.mkdir()
        (evidence / "report.json").write_text(json.dumps(dict(
            status=status, cases_total=120, passed_cases=120 if status == "qualified" else 114,
            failed_cases=0 if status == "qualified" else 6)))
        (evidence / "candidate.hex").write_bytes(b"0000\n")
        if status == "qualified":
            (evidence / "qualified.hex").write_bytes(b"0000\n")
        return evidence

    def test_missing_report_or_container_error_is_invalid_not_rejection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaisesRegex(ValueError, "Runtime exited"):
                M.verify_result(root, 125)
            self.evidence(root)
            with self.assertRaisesRegex(ValueError, "Runtime exited"):
                M.verify_result(root, 125)

    def test_report_profile_and_routing_must_match_request(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.evidence(root)
            with self.assertRaisesRegex(ValueError, "requested hardware_profile"):
                M.verify_result(root, 0, expected=dict(hardware_profile="flex-v3"))

    def test_empty_external_candidate_rejected_before_docker(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "recipe.json").write_text(json.dumps(dict(address=32, pointer=14, data_byte=1, fall_in_byte=3)))
            (root / "candidate.hex").write_bytes(b"")
            from types import SimpleNamespace
            args = SimpleNamespace(candidate=True, hardware_profile="flex-v3", engine=0,
                                   pin_mapping="0,1,2,3", writable_mask="0x4")
            with self.assertRaisesRegex(ValueError, "1..128"):
                M.validate_inputs(root, args)

    def test_rejected_candidate_has_no_qualified_image(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            evidence = self.evidence(root, "rejected")
            self.assertEqual(M.verify_result(root, 1)["status"], "rejected")
            (evidence / "qualified.hex").write_bytes(b"0000\n")
            with self.assertRaisesRegex(ValueError, "Only qualified"):
                M.verify_result(root, 1)

    def test_external_candidate_must_match_exact_captured_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            evidence = self.evidence(root)
            candidate = root / "input.hex"
            candidate.write_bytes(b"ABCD\r\n")
            (evidence / "candidate-input.hex").write_bytes(candidate.read_bytes())
            self.assertEqual(M.verify_result(root, 0, candidate)["status"], "qualified")
            candidate.write_bytes(b"ABCD\n")
            with self.assertRaisesRegex(ValueError, "captured input"):
                M.verify_result(root, 0, candidate)

    def test_existing_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            marker = Path(temp) / "receipt.json"
            marker.write_text("keep")
            arguments = ["--platform", "linux/arm64", "--recipe", "missing.json", "--output", temp,
                         "--hardware-profile", "flex-v3", "--engine", "0", "--pin-mapping", "0,1,2,3",
                         "--writable-mask", "0x4"]
            with patch.object(M, "local_docker", side_effect=AssertionError("must not call Docker")):
                self.assertEqual(M.main(arguments), 2)
            self.assertEqual(marker.read_text(), "keep")

    def test_git_archive_rejects_symlinks_and_parent_paths(self):
        for leaf, symlink in (("../escape", False), ("link", True)):
            with self.subTest(leaf=leaf), tempfile.TemporaryDirectory() as temp:
                archive = Path(temp) / "source.tar"
                with tarfile.open(archive, "w") as stream:
                    member = tarfile.TarInfo(leaf)
                    if symlink:
                        member.type, member.linkname = tarfile.SYMTYPE, "outside"
                        stream.addfile(member)
                    else:
                        member.size = 1
                        stream.addfile(member, io.BytesIO(b"x"))
                with self.assertRaisesRegex(ValueError, "unsafe"):
                    M.extract_source(archive, Path(temp) / "checkout")

    def test_timeout_and_interrupt_remove_only_the_owned_container(self):
        for error in (subprocess.TimeoutExpired("docker", 900), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                cleanup = {}
                removed = subprocess.CompletedProcess(["docker", "rm"], 0, "owned\n", "")
                with patch.object(M.subprocess, "run", side_effect=[error, removed]) as execute:
                    with self.assertRaises(type(error)):
                        M.execute_owned(["docker"], "owned", ["docker", "run", "--name", "owned"], io.StringIO(), cleanup)
                self.assertEqual(execute.call_args_list[-1].args[0], ["docker", "rm", "--force", "owned"])
                self.assertTrue(cleanup["complete"])

    def test_interrupt_before_container_still_leaves_invalid_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "fresh"
            arguments = ["--platform", "linux/arm64", "--recipe", "missing.json", "--output", str(output),
                         "--hardware-profile", "flex-v3", "--engine", "0", "--pin-mapping", "0,1,2,3",
                         "--writable-mask", "0x4"]
            with patch.object(M, "checked", side_effect=KeyboardInterrupt()):
                self.assertEqual(M.main(arguments), 2)
            receipt = json.loads((output / "receipt.json").read_text())
            self.assertEqual(receipt["status"], "invalid")
            self.assertEqual(receipt["reason"], "KeyboardInterrupt")


class LauncherReceipts(unittest.TestCase):
    """Exercise the CLI result contract with the external runtime stubbed out."""

    def launch(self, status="qualified", fault=None):
        def command_output(command, **kwargs):
            if command[0] == "docker":
                return json.dumps({"Arch": "arm64"})
            if command[1] == "rev-parse":
                return "a" * 40
            return ""

        def qualification(docker, args, output, inputs, identity, requested, receipt):
            if fault == "cleanup":
                raise RuntimeError("Could not confirm cleanup of owned container")
            execution = output / "execution"
            execution.mkdir()
            architecture = "amd64" if fault == "architecture" else "arm64"
            (execution / "runtime-tools.json").write_text(json.dumps(
                {"package_architecture": architecture}))
            report = {"status": status, "passed_cases": 120 if status == "qualified" else 96,
                      "failed_cases": 0 if status == "qualified" else 24}
            (execution / "qualification").mkdir()
            (execution / "qualification/report.json").write_text(json.dumps(report))
            if fault == "inputs":
                (inputs / "recipe.json").write_text("{}")
            return report

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            recipe = root / "recipe.json"
            recipe.write_text(json.dumps(dict(address=55, pointer=44, data_byte=0, fall_in_byte=7)))
            output = root / "run"
            arguments = ["--platform", "linux/arm64", "--recipe", str(recipe), "--output", str(output),
                         "--hardware-profile", "flex-v3", "--engine", "1",
                         "--pin-mapping", "7,2,5,0", "--writable-mask", "4"]
            with patch.multiple(M, checked=command_output, local_docker=lambda: ["docker", "--host", "unix:///local.sock"],
                                check_recipe_source=lambda root: None,
                                prepare_runtime=lambda *args: "sha256:" + "b" * 64,
                                run_qualification=qualification):
                code = M.main(arguments)
            return code, json.loads((output / "receipt.json").read_text())

    def test_qualification_and_rejection_keep_the_requested_configuration(self):
        for status, expected_code in (("qualified", 0), ("rejected", 1)):
            with self.subTest(status=status):
                code, receipt = self.launch(status)
                self.assertEqual((code, receipt["status"]), (expected_code, status))
                self.assertEqual(receipt["schema"], "recipe-portable-execution-v1")
                self.assertEqual(receipt["source_commit"], "a" * 40)
                self.assertEqual(receipt["hardware_profile"], "flex-v3")
                self.assertEqual(receipt["engine"], 1)
                self.assertEqual(receipt["pin_mapping"], [7, 2, 5, 0])
                self.assertEqual(receipt["writable_mask"], 4)
                self.assertEqual(receipt["passed_cases"] + receipt["failed_cases"], 120)

    def test_late_validation_or_cleanup_failure_cannot_produce_success(self):
        for fault, reason in (("inputs", "Captured inputs changed"),
                              ("architecture", "Observed tool architecture"),
                              ("cleanup", "Could not confirm cleanup")):
            with self.subTest(fault=fault):
                code, receipt = self.launch(fault=fault)
                self.assertEqual((code, receipt["status"]), (2, "invalid"))
                self.assertIn(reason, receipt["reason"])


if __name__ == "__main__":
    unittest.main()
