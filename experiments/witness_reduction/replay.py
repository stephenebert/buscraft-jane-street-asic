#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Local, retained public-loader replays for the frozen reduction pilot.

Every cache miss compiles and generates its stimulus and bench from an exported
source snapshot in an isolated Python process. Only the existing public loader
and unchanged RTL execute. The independent observer decides whether a trace
preserves the declared fault; infrastructure errors are retained and raised.
"""
import argparse
import copy
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
HERE = "experiments/witness_reduction"
PLAN_SHA256 = "29a122d2c6cc0394042ad848fc13343a73a8887f54ee67009b5813432acbd3f6"
IMAGE = "sha256:2865102e90dd6dcb7295bb74f0a0d6f486e33621f386987c1ffb97dad970e80f"
PROGRAMS = {
    "original": ("experiments.robust_trigger.program", 61,
        "088a76b03b45abb249685d78fde07d0880be8eae28de1f29ee9b70f0b2311cae"),
    "repaired": ("experiments.transaction_lifetime.program", 64,
        "2871ad9dde2a1f9d5f7771623e27d781a74b24905dd3aa0786b17ae79aeb0dd6"),
}
INPUTS = (
    "LICENSE", "tools/protocol_program.py", "tools/uart_program.py", "test/test_programmable_output.py",
    "src/project.v", "src/programmable_output.v",
    "experiments/robust_trigger/run.py", "experiments/robust_trigger/stimulus.py",
    "experiments/robust_trigger/program.py", "experiments/robust_trigger/plan.json",
    "experiments/transaction_lifetime/program.py", "experiments/transaction_lifetime/audit.py",
    "experiments/transaction_lifetime/run.py", "experiments/transaction_lifetime/repair_run.py",
    "experiments/transaction_lifetime/plan.json", "experiments/transaction_lifetime/repair-plan.json",
    HERE + "/plan.json", HERE + "/grammar.py", HERE + "/reduce.py", HERE + "/replay.py",
    HERE + "/audit.py",
)
PINNED = {
    HERE + "/plan.json": PLAN_SHA256,
    "experiments/robust_trigger/program.py":
        "1d21251834313cff74a41af0066395ca858efffee79c8f062fdcd9ca855f032c",
    "experiments/transaction_lifetime/program.py":
        "44afae9333b29252052ca53b70657fc6bf75f0590a18265cf82bba3f61d39bee",
    "experiments/transaction_lifetime/audit.py":
        "22f8dff77bff4a711a8bd8e058acd7a1f5836bd0c7263d1ea1d09d1365c63127",
    "src/project.v": "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c",
    "src/programmable_output.v": "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a",
    "tools/protocol_program.py": "34f2ccd64301666c9edc547b50023127f4a7ea2cdf6b378d28c0d5195b160c56",
}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def _materialize(directory, variant):
    """Executed only by the isolated snapshot worker; no live compiler imports."""
    import importlib
    from experiments.robust_trigger.run import make_bench, program_hash
    from experiments.witness_reduction import grammar

    plan = read(ROOT / HERE / "plan.json")
    if digest(ROOT / HERE / "plan.json") != PLAN_SHA256:
        raise ValueError("Frozen reduction plan changed")
    actions = grammar.canonical(read(directory / "actions.json"))
    grammar.validate(actions, plan["recipe"])
    save(directory / "actions.json", actions)
    generated = grammar.stimulus(actions, plan["recipe"], plan["half_period_ps"], plan["phase_ps"])
    save(directory / "stimulus.json", generated)
    module_name, expected_words, expected_sha = PROGRAMS[variant]
    compiler = importlib.import_module(module_name)
    program = dict(engines=[dict(words=compiler.firmware(plan["recipe"]).words)], bits_per_word=16)
    words = program["engines"][0]["words"]
    if len(words) != expected_words or not all(type(word) is int and 0 <= word < 65536 for word in words):
        raise ValueError("Pinned program width or length changed")
    program["program_sha256"] = program_hash(program)
    if program["program_sha256"] != expected_sha:
        raise ValueError("Pinned original or existing repair program changed")
    programs = {plan["recipe"]["id"]: program}
    save(directory / "firmware.json", programs)
    (directory / "programs" / "mcp-0.hex").write_text("".join(f"{word:04x}\n" for word in words))
    (directory / "bench.v").write_text(make_bench("ours", [generated], programs))
    save(directory / "generation.json", dict(size=grammar.size(actions), variant=variant,
        compiler=module_name.replace(".", "/") + ".py", words=len(words),
        program_sha256=program["program_sha256"]))


def _classify(directory):
    """Decode only recorded public ports, independently of stimulus generation."""
    from experiments.witness_reduction import audit

    plan = read(ROOT / HERE / "plan.json")
    rows = []
    with (directory / "raw" / "witness.csv").open() as stream:
        for values in csv.reader(stream):
            if len(values) != len(audit.ROW_FIELDS):
                raise ValueError("Wrong raw observation column count")
            rows.append(dict(zip(audit.ROW_FIELDS, map(int, values))))
    save(directory / "observations.json", rows)
    result = audit.classify(rows, read(directory / "actions.json"), plan["recipe"],
                            plan["half_period_ps"], plan["phase_ps"])
    save(directory / "classification.json", result)


class ReplayOracle:
    """A fresh run, source snapshot and private in-memory cache per algorithm."""

    def __init__(self, output, source_root=ROOT):
        self.source_root = Path(source_root).resolve(strict=True)
        self.output = Path(output).resolve()
        if self.source_root / "build" not in self.output.parents or not self.output.name.startswith("witness-reduction-"):
            raise ValueError("Use a new build/witness-reduction-* execution directory")
        self._started = time.monotonic()
        self._cache = {}
        self._requests = []
        self._execution_count = 0
        self._finished = False
        self._failed = False
        self._receipt = None
        self.source_map = {name: self.source_root / name for name in INPUTS}
        self.manifest = {name: digest(path) for name, path in self.source_map.items()}
        for name, checksum in PINNED.items():
            if self.manifest[name] != checksum:
                raise ValueError("Frozen source changed: " + name)
        self.output.mkdir(parents=True, exist_ok=False)
        save(self.output / "status.json", dict(status="preparing"))
        self.snapshot = self.output / "source"
        for name, source in self.source_map.items():
            target = self.snapshot / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        save(self.output / "source-manifest.json", self.manifest)
        shutil.copyfile(self.source_root / HERE / "plan.json", self.output / "plan.json")
        (self.output / "requests.jsonl").write_text("")
        (self.output / "cases").mkdir()
        self.docker_host = "unix://" + str(Path.home() / ".docker/run/docker.sock")
        self.docker = ["docker", "--host", self.docker_host]
        command = self.docker + ["image", "inspect", IMAGE]
        save(self.output / "runtime-inspect-command.json", command)
        inspect_log = self.output / "runtime-inspect.log"
        inspect_log.write_text("")
        try:
            inspected = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
            inspect_log.write_text(inspected.stdout + inspected.stderr)
            if inspected.returncode:
                raise RuntimeError("Pinned local Docker image could not be inspected")
            image = json.loads(inspected.stdout)[0]
            if image["Id"] != IMAGE or image["Architecture"] != "arm64" or image["Os"] != "linux":
                raise ValueError("Unexpected local runtime identity")
            save(self.output / "runtime.json", image)
            save(self.output / "status.json", dict(status="ready", image=IMAGE))
        except Exception as error:
            with inspect_log.open("a") as log:
                if isinstance(error, subprocess.TimeoutExpired):
                    for partial in (error.stdout, error.stderr):
                        if partial:
                            log.write(partial.decode(errors="replace") if isinstance(partial, bytes) else partial)
                log.write("\nREPLAY_INFRASTRUCTURE_ERROR: " + str(error) + "\n")
            save(self.output / "status.json", dict(status="infrastructure_error", error=str(error)))
            raise

    @property
    def request_count(self):
        return len(self._requests)

    @property
    def execution_count(self):
        return self._execution_count

    @property
    def cache_hits(self):
        return sum(request["cache_hit"] for request in self._requests)

    @property
    def requests(self):
        return copy.deepcopy(self._requests)

    def _unchanged(self):
        def matches(root):
            return all((root / name).is_file() and digest(root / name) == checksum
                       for name, checksum in self.manifest.items())
        return matches(self.source_root), matches(self.snapshot)

    def _record(self, request):
        with (self.output / "requests.jsonl").open("a") as stream:
            stream.write(json.dumps(request, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        self._requests.append(copy.deepcopy(request))

    def _commands(self, directory, variant):
        worker = [sys.executable, "-B", "-I", str(self.snapshot / HERE / "replay.py")]
        common = self.docker + ["run", "--rm", "--pull", "never", "--platform", "linux/arm64",
            "--init", "--user", f"{os.getuid()}:{os.getgid()}", "--network", "none", "--read-only",
            "--tmpfs", "/tmp:rw,nosuid,nodev,size=256m,mode=1777",
            "--mount", f"type=bind,source={self.snapshot},target=/source,readonly",
            "--mount", f"type=bind,source={directory},target=/work",
            "--workdir", "/work", "--entrypoint", "/usr/bin/env", IMAGE]
        return dict(
            materialize=worker + ["--worker", "materialize", "--case", str(directory), "--variant", variant],
            compile=common + ["/opt/oss-cad-suite/bin/iverilog", "-g2012", "-s", "bench",
                "-o", "/work/simulation.vvp", "/work/bench.v", "/source/src/project.v",
                "/source/src/programmable_output.v"],
            simulation=common + ["/opt/oss-cad-suite/bin/vvp", "/work/simulation.vvp"],
            classify=worker + ["--worker", "classify", "--case", str(directory)],
        )

    def evaluate(self, actions, variant="original", purpose="search"):
        if self._finished or self._failed:
            raise RuntimeError("This oracle has already finished or failed")
        if variant not in PROGRAMS or type(purpose) is not str or not purpose:
            raise ValueError("Unknown firmware variant or empty request purpose")
        started = time.monotonic()
        actions = copy.deepcopy(actions)
        key = json.dumps(dict(actions=actions, variant=variant), sort_keys=True, separators=(",", ":"))
        call_id = f"req{self.request_count + 1:06d}"
        request = dict(call_id=call_id, actions=actions, variant=variant, purpose=purpose)
        if key in self._cache:
            result = copy.deepcopy(self._cache[key])
            result.update(call_id=call_id, cache_hit=True, elapsed_s=time.monotonic() - started)
            self._record(dict(request, **result))
            return result
        self._execution_count += 1
        evaluation_id = f"case{self.execution_count:06d}"
        directory = self.output / "cases" / evaluation_id
        directory.mkdir()
        (directory / "programs").mkdir()
        (directory / "raw").mkdir()
        save(directory / "actions.json", actions)
        commands = self._commands(directory, variant)
        save(directory / "commands.json", commands)
        returncodes = {step: None for step in commands}
        receipt = dict(schema="witness-reduction-case-v1", evaluation_id=evaluation_id, variant=variant,
            image=IMAGE, network="none", docker_host=self.docker_host, plan_sha256=PLAN_SHA256,
            source_manifest_sha256=digest(self.output / "source-manifest.json"), returncodes=returncodes)
        result = dict(call_id=call_id, evaluation_id=evaluation_id, cache_hit=False,
                      case_path=str(directory.relative_to(self.output)))
        try:
            if self._unchanged() != (True, True):
                raise RuntimeError("Source changed before replay")
            for step, command in commands.items():
                logfile = directory / ("classification.log" if step == "classify" else step + ".log")
                with logfile.open("w") as log:
                    try:
                        process = subprocess.run(command, cwd=self.snapshot, stdout=log,
                            stderr=subprocess.STDOUT, timeout=300, check=False)
                    except subprocess.TimeoutExpired:
                        log.write("\nREPLAY_INFRASTRUCTURE_ERROR: process timed out\n")
                        raise
                returncodes[step] = process.returncode
                if process.returncode:
                    raise RuntimeError("Replay command failed; see " + str(logfile))
                if step == "simulation":
                    text = logfile.read_text()
                    if "MATRIX_COMPLETE" not in text or "CASE_COMPLETE witness" not in text:
                        raise RuntimeError("Declared simulation did not finish")
            source_unchanged, snapshot_unchanged = self._unchanged()
            if not source_unchanged or not snapshot_unchanged:
                raise RuntimeError("Source changed during replay")
            audit = read(directory / "classification.json")
            if audit["classification"] not in ("invalid", "pass", "same_fault", "other_failure"):
                raise RuntimeError("Unknown independent classification")
            result.update(classification=audit["classification"], audit=audit,
                size=read(directory / "generation.json")["size"], elapsed_s=time.monotonic() - started)
            receipt.update(status="complete", elapsed_s=result["elapsed_s"], source_unchanged=True,
                           snapshot_unchanged=True)
        except Exception as error:
            self._failed = True
            source_unchanged, snapshot_unchanged = self._unchanged()
            receipt.update(status="infrastructure_error", error=str(error),
                elapsed_s=time.monotonic() - started, source_unchanged=source_unchanged,
                snapshot_unchanged=snapshot_unchanged)
            result.update(classification="infrastructure_error", audit=None, size=None,
                          elapsed_s=receipt["elapsed_s"], error=str(error))
            self._seal_case(directory, receipt)
            self._record(dict(request, **result))
            save(self.output / "status.json", dict(status="infrastructure_error", evaluation_id=evaluation_id,
                                                  error=str(error)))
            raise
        self._seal_case(directory, receipt)
        self._record(dict(request, **result))
        self._cache[key] = copy.deepcopy(result)
        save(self.output / "status.json", dict(status="running", request_count=self.request_count,
            execution_count=self.execution_count, cache_hits=self.cache_hits))
        return result

    @staticmethod
    def _seal_case(directory, receipt):
        receipt["artifact_sha256"] = {str(path.relative_to(directory)): digest(path)
            for path in sorted(directory.rglob("*")) if path.is_file() and path.name != "execution.json"}
        save(directory / "execution.json", receipt)

    def finish(self):
        """Seal execution accounting and check both live and exported sources."""
        if self._finished:
            return copy.deepcopy(self._receipt)
        source_unchanged, snapshot_unchanged = self._unchanged()
        ok = source_unchanged and snapshot_unchanged and not self._failed
        self._receipt = dict(schema="witness-reduction-execution-v1", status="complete" if ok else "failed",
            plan_sha256=PLAN_SHA256, image=IMAGE, network="none", docker_host=self.docker_host,
            request_count=self.request_count, execution_count=self.execution_count, cache_hits=self.cache_hits,
            elapsed_s=time.monotonic() - self._started, source_unchanged=source_unchanged,
            snapshot_unchanged=snapshot_unchanged, source_manifest_sha256=digest(self.output / "source-manifest.json"),
            requests_sha256=digest(self.output / "requests.jsonl"),
            cases={path.parent.name: digest(path) for path in sorted((self.output / "cases").glob("*/execution.json"))})
        save(self.output / "execution.json", self._receipt)
        save(self.output / "status.json", dict(status=self._receipt["status"], request_count=self.request_count,
            execution_count=self.execution_count, cache_hits=self.cache_hits,
            source_unchanged=source_unchanged, snapshot_unchanged=snapshot_unchanged))
        self._finished = True
        if not ok:
            raise RuntimeError("Replay run failed or source changed; inspect retained receipts")
        return copy.deepcopy(self._receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", choices=("materialize", "classify"))
    parser.add_argument("--case", type=Path)
    parser.add_argument("--actions", type=Path, help="JSON action list to replay once")
    parser.add_argument("--output", type=Path, help="New build/witness-reduction-* directory")
    parser.add_argument("--variant", choices=tuple(PROGRAMS), default="original")
    args = parser.parse_args()
    # -I omits the script directory and environment paths. Explicitly use only
    # this snapshot's project modules in addition to the Python standard path.
    sys.path.insert(0, str(ROOT))
    if args.worker:
        if args.case is None or args.actions is not None or args.output is not None:
            parser.error("A worker requires --case and accepts no --actions or --output")
        if args.worker == "materialize":
            _materialize(args.case.resolve(strict=True), args.variant)
        else:
            _classify(args.case.resolve(strict=True))
    else:
        if args.actions is None or args.output is None or args.case is not None:
            parser.error("A replay requires --actions and --output")
        oracle = ReplayOracle(args.output)
        result = oracle.evaluate(read(args.actions), variant=args.variant, purpose="replay")
        oracle.finish()
        print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
