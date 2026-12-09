"""Recovery input checks must remain active when Python removes assertions."""

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "experiments/application_recovery_paths/run.py"
MODES = (
    ("normal", (), None),
    ("-O", ("-O",), None),
    ("-OO", ("-OO",), None),
    ("environment-1", (), "1"),
    ("environment-2", (), "2"),
)

# Run the real prepare/execute functions in fresh optimized interpreters. All
# inputs are synthetic bytes. Only git identification is stubbed during prepare;
# compiling or launching any external process is forbidden for rejected cases.
DRIVER = r'''
import contextlib, importlib.util, io, json, os, pathlib, sys, tempfile, types
spec = importlib.util.spec_from_file_location("recovery_runner", sys.argv[1])
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
scenario = sys.argv[2]
with tempfile.TemporaryDirectory() as folder:
    base = pathlib.Path(folder)
    root = base / "source"
    root.mkdir()
    runner.ROOT = root
    for name in sorted(runner.FIXTURE_SOURCES):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic source " + name)
    plan = root / "experiments/application_recovery_paths/plan.json"
    plan.parent.mkdir(parents=True)
    plan.write_text(json.dumps({"cases": [{"id": "healthy"}]}))
    runner.sources = lambda: {p.relative_to(root).as_posix(): runner.sha(p)
                              for p in root.rglob("*") if p.is_file()}
    artifacts = base / "artifacts"
    kernel = artifacts / "kernel-artifacts"
    kernel.mkdir(parents=True)
    (kernel / "Image").write_bytes(b"synthetic kernel")
    (kernel / "config").write_bytes(b"synthetic kernel config")
    fixture = base / "fixture/kernel_fixture.ko"
    fixture.parent.mkdir()
    fixture.write_bytes(b"synthetic fixture")
    build_log = fixture.parent / "fixture-build.log"
    build_log.write_text("synthetic build succeeded")
    receipt = {
        "schema": "stalled-host-linux-fixture-build-v1", "exit_code": 0,
        "fixture_sha256": runner.sha(fixture),
        "kernel_image_sha256": runner.sha(kernel / "Image"),
        "kernel_config_sha256": runner.sha(kernel / "config"),
        "sources": {name: runner.sha(root / name)
                    for name in runner.FIXTURE_SOURCES},
    }
    args = types.SimpleNamespace(output=base / "out", artifacts=artifacts,
        fixture=fixture, phase="measured", runtime_image=runner.IMAGE, timeout=10)
    if scenario == "prepare-runtime": args.runtime_image = "mutable:latest"
    elif scenario == "prepare-build-failed": receipt["exit_code"] = 1
    elif scenario == "prepare-build-bool": receipt["exit_code"] = False
    elif scenario == "prepare-fixture": receipt["fixture_sha256"] = "0" * 64
    elif scenario == "prepare-kernel": receipt["kernel_image_sha256"] = "0" * 64
    elif scenario == "prepare-config": receipt["kernel_config_sha256"] = "0" * 64
    elif scenario == "prepare-source": receipt["sources"][sorted(runner.FIXTURE_SOURCES)[0]] = "0" * 64
    elif scenario == "prepare-empty-sources": receipt["sources"] = {}
    elif scenario == "prepare-missing-source": receipt["sources"].pop(sorted(runner.FIXTURE_SOURCES)[0])
    elif scenario == "prepare-log": build_log.unlink()
    runner.save(fixture.parent / "fixture-build.json", receipt)
    launches = []
    def forbidden(*args, **kwargs):
        launches.append(str(args[0]) if args else "unknown")
        raise RuntimeError("unexpected external tool launch")
    runner.subprocess.run = forbidden
    runner.subprocess.Popen = forbidden
    runner.subprocess.check_output = lambda *args, **kwargs: "1" * 40 + "\n"
    if scenario.startswith("prepare-"):
        try:
            with contextlib.redirect_stdout(io.StringIO()): runner.prepare(args)
        except ValueError as error:
            if args.output.exists() or launches:
                raise RuntimeError("invalid prepare created output or launched a tool")
            print(json.dumps({"status": "rejected", "error": str(error), "launches": launches}))
        else:
            raise RuntimeError("invalid prepare was accepted")
    else:
        with contextlib.redirect_stdout(io.StringIO()): runner.prepare(args)
        freeze_path = args.output / "freeze.json"
        freeze = runner.read(freeze_path)
        if freeze["source_manifest"] != runner.sources():
            raise RuntimeError("valid prepare captured wrong sources")
        if freeze["fixture_sha256"] != runner.sha(args.output / "binaries/kernel_fixture.ko"):
            raise RuntimeError("valid prepare captured wrong fixture")
        os.environ["STALLED_RUNTIME_ID"] = runner.IMAGE
        if scenario == "run-runtime": os.environ["STALLED_RUNTIME_ID"] = "sha256:" + "f" * 64
        elif scenario == "run-runtime-format":
            freeze["image"] = "mutable:latest"
            os.environ["STALLED_RUNTIME_ID"] = freeze["image"]
        elif scenario == "run-source": (root / sorted(runner.FIXTURE_SOURCES)[0]).write_text("changed")
        elif scenario == "run-captured-source": (args.output / "source" / sorted(runner.FIXTURE_SOURCES)[0]).write_text("changed")
        elif scenario == "run-kernel": (kernel / "Image").write_bytes(b"changed")
        elif scenario == "run-config": (kernel / "config").write_bytes(b"changed")
        elif scenario == "run-fixture": (args.output / "binaries/kernel_fixture.ko").write_bytes(b"changed")
        elif scenario == "run-plan": freeze["plan"] = {"cases": []}
        elif scenario == "run-schema": freeze["schema"] = "unknown"
        elif scenario != "valid": raise RuntimeError("unknown scenario")
        runner.save(freeze_path, freeze)
        runner.subprocess.check_output = forbidden
        if scenario == "valid":
            # A valid prepare must pass all execute preflight checks and reach
            # the compiler boundary, where this synthetic test deliberately stops.
            try: runner.execute(args)
            except RuntimeError as error:
                if str(error) != "unexpected external tool launch" or len(launches) != 1 or "gcc" not in launches[0]:
                    raise
            else: raise RuntimeError("valid run did not reach compiler boundary")
            print(json.dumps({"status": "valid-preflight", "launches": launches}))
        else:
            try: runner.execute(args)
            except ValueError as error:
                if launches: raise RuntimeError("invalid execute launched a tool")
                print(json.dumps({"status": "rejected", "error": str(error), "launches": launches}))
            else: raise RuntimeError("invalid execute was accepted")
'''


class RecoveryValidationTests(unittest.TestCase):
    def probe(self, mode, scenario):
        name, flags, optimize = mode
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        env.pop("PYTHONOPTIMIZE", None)
        if optimize is not None:
            env["PYTHONOPTIMIZE"] = optimize
        result = subprocess.run(
            [sys.executable, *flags, "-B", "-c", DRIVER, str(RUNNER), scenario],
            capture_output=True, text=True, env=env, timeout=20,
        )
        self.assertEqual(result.returncode, 0, (name, scenario, result.stdout, result.stderr))
        return json.loads(result.stdout)

    def test_invalid_prepare_rejected_before_output_or_tools_in_every_mode(self):
        cases = {
            "prepare-runtime": "immutable runtime",
            "prepare-build-failed": "fixture build did not succeed",
            "prepare-build-bool": "fixture build did not succeed",
            "prepare-fixture": "fixture build/module differ",
            "prepare-kernel": "fixture build/kernel Image differ",
            "prepare-config": "fixture build/kernel configuration differ",
            "prepare-source": "fixture build source differs",
            "prepare-empty-sources": "fixture build source set differs",
            "prepare-missing-source": "fixture build source set differs",
            "prepare-log": "fixture build log missing",
        }
        for mode in MODES:
            for case, error in cases.items():
                with self.subTest(mode=mode[0], case=case):
                    result = self.probe(mode, case)
                    self.assertEqual(result["status"], "rejected")
                    self.assertIn(error, result["error"])
                    self.assertEqual(result["launches"], [])

    def test_invalid_run_rejected_before_tools_in_every_mode(self):
        cases = {
            "run-runtime": "runtime invocation identity not bound",
            "run-runtime-format": "immutable runtime",
            "run-source": "source differs from freeze",
            "run-captured-source": "captured source differs from freeze",
            "run-kernel": "kernel Image differs from freeze",
            "run-config": "kernel configuration differs from freeze",
            "run-fixture": "fixture differs from freeze",
            "run-plan": "plan differs from freeze",
            "run-schema": "invalid freeze schema",
        }
        for mode in MODES:
            for case, error in cases.items():
                with self.subTest(mode=mode[0], case=case):
                    result = self.probe(mode, case)
                    self.assertEqual(result["status"], "rejected")
                    self.assertIn(error, result["error"])
                    self.assertEqual(result["launches"], [])

    def test_valid_synthetic_prepare_and_run_preflight_in_every_mode(self):
        for mode in MODES:
            with self.subTest(mode=mode[0]):
                result = self.probe(mode, "valid")
                self.assertEqual(result["status"], "valid-preflight")
                self.assertEqual(len(result["launches"]), 1)


if __name__ == "__main__":
    unittest.main()
