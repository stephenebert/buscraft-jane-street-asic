#!/usr/bin/env python3
"""Compare two frozen evidence producers using a model-free RTL consumer tree."""

import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_program_timing import SOURCES

PLAN_COMMIT = "7f528357f6bdefda52d7038c15fd6aebaab53a55"
FROZEN = ("docs/archive/plans/workflow-comparison-plan.md", "experiments/workflow_comparison_contracts.json")
EXTRA = ("tools/check_workflow_comparison.py", "tools/conventional_timing_workflow.py",
         "tools/replay_workflow_export.py", "test/test_workflow_comparison_replay.py")
DETACHED = ("tools/replay_workflow_export.py", "test/test_workflow_comparison_replay.py",
            "test/test_spi_timing_contract.py", "test/test_uart_timing_contract.py",
            "test/test_programmable_output.py", "test/flex_timing_pins.py",
            "tools/uart_program.py", "tools/hardware_profile.py", "tools/protocol_program.py", "test/Makefile",
            "test/tb.v", "src/programmable_output.v", "src/project.v")
OMITTED = ("tools/program_timing.py", "tools/spi_timing_contract.py", "tools/check_program_timing.py",
           "tools/conventional_timing_workflow.py", "tools/check_workflow_comparison.py", *FROZEN)
SPI_FIELDS = ("response", "command_readback", "setup_units", "hold_units", "response_sample_units",
              "response_enabled", "ownership_ok", "fault", "paused", "released")
UART_FIELDS = ("readback", "paused", "fault", "released", "ownership_ok")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def hashes(names):
    return {name: file_hash(ROOT / name) for name in names}


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n")


def read(path):
    return json.loads(path.read_text())


def exact(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(b, dict):
        return a.keys() == b.keys() and all(exact(a[k], v) for k, v in b.items())
    if isinstance(b, list):
        return len(a) == len(b) and all(exact(x, y) for x, y in zip(a, b))
    return a == b


def frozen_sources(names):
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    for name in names:
        revision = PLAN_COMMIT if name in FROZEN else commit
        old = subprocess.check_output(["git", "show", revision + ":" + name], cwd=ROOT)
        require(old == (ROOT / name).read_bytes(), "uncommitted or changed frozen input: " + name)
    return commit


def execute(command, log, cwd, accepted=(0,)):
    env = os.environ.copy()
    for key in ("PYTHONPATH", "PYTHONHOME", "PYTHONOPTIMIZE", "COCOTB_TESTCASE", "COCOTB_TEST_FILTER",
                "TESTCASE", "MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES"):
        env.pop(key, None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    with log.open("w") as stream:
        result = subprocess.run(command, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=900)
    require(result.returncode in accepted, f"exit {result.returncode}: see {log}")
    return result.returncode


def row_key(contract, case):
    return ((case["high_clocks"], case["low_clocks"]) if contract["protocol"] == "spi_echo"
            else (case["bit_period_units"],))


def identity(contract, case):
    keys = (("command", "high_clocks", "low_clocks", "phase_units")
            if contract["protocol"] == "spi_echo" else
            ("command", "bit_period_units", "start_phase_ps", "end_guard_clocks"))
    return {key: case[key] for key in keys}


def declared_identities(contract):
    timing = contract["timing"]
    if contract["protocol"] == "spi_echo":
        return [dict(command=c, high_clocks=h, low_clocks=l, phase_units=p)
                for h in timing["high_clocks"] for l in timing["low_clocks"]
                for c in contract["commands"] for p in (0, 8)]
    cases = []
    for period in timing["bit_period_units"]:
        boundaries = sorted({(-j * period * 3125) % 50000 for j in range(11)})
        phases = []
        for index, left in enumerate(boundaries):
            right = boundaries[index + 1] if index + 1 < len(boundaries) else 50000
            phases.extend((left, (left + right) // 2))
        cases.extend(dict(command=c, bit_period_units=period, start_phase_ps=p,
                          end_guard_clocks=timing["end_guard_clocks"])
                     for c in contract["commands"] for p in phases)
    return cases


def audit_rows(contract, baseline, candidate, metrics):
    cases = baseline["cases"]
    ids = [digest(case)[:24] for case in declared_identities(contract)]
    require(Counter(case["id"] for case in cases) == Counter(ids), "baseline does not enumerate declared family")
    require(Counter(row["id"] for row in metrics["cases"]) == Counter(ids), "baseline RTL coverage differs")
    raw = {row["id"]: row for row in metrics["cases"]}
    groups = {}
    for case in cases:
        require(case["id"] == digest(identity(contract, case))[:24], "case identity changed")
        groups.setdefault(row_key(contract, case), []).append((case, raw[case["id"]]))
    for rows in (baseline["rows"], candidate["analysis"]["rows"]):
        require(len({row_key(contract, row) for row in rows}) == len(rows), "duplicate timing rows")
    left = {row_key(contract, row): row for row in baseline["rows"]}
    right = {row_key(contract, row): {k: v for k, v in row.items() if k != "counterexample"}
             for row in candidate["analysis"]["rows"]}
    require(exact(left, right), "producer operating limits or failure counts disagree")
    require(set(groups) == set(left), "row coverage differs")
    for key, pairs in groups.items():
        summary = left[key]
        failures = dict.fromkeys(summary["failed_cases_by_requirement"], 0)
        setups, holds = [], []
        for case, row in pairs:
            checks = dict(row["requirements"])
            if contract["protocol"] == "spi_echo":
                phase = case["phase_units"]
                setups.append(min(row["setup_units"]) - phase)
                holds.append(min(value if bound or phase == 0 else value - (16 - phase)
                                 for value, bound in zip(row["hold_units"], row["hold_lower_bound"])))
                checks.update(setup=setups[-1] >= contract["timing"]["setup_clocks"] * 16,
                              hold=holds[-1] >= contract["timing"]["hold_clocks"] * 16)
            for field, okay in checks.items():
                failures[field] += not okay
        require(exact(summary["failed_cases_by_requirement"], failures), "pin-reconstructed failure counts differ")
        require(summary["cases"] == len(pairs) and summary["passed"] is (not any(failures.values())),
                "pin-reconstructed row decision differs")
        if setups:
            require(summary["setup_infimum_units"] == min(setups)
                    and summary["hold_infimum_units"] == min(holds), "pin-reconstructed affine bounds differ")
    return dict(complete_cases=len(cases), timing_rows=len(left), exact_rows_match=True,
                pin_reconstructed_rows_match=True, rows=list(left.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new artifact directory")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    report = dict(schema_version=1, status="incomplete", plan_commit=PLAN_COMMIT,
                  decision="unresolved", programs={}, controls={},
                  limitations=["Conventional Python construction, not an UPPAAL or pioemu product benchmark",
                               "Shared ISA, waveform and phase machinery; not an independent timing-method implementation",
                               "Previously studied firmware and grids; no blind fault discovery",
                               "Zero per-revision edits do not measure setup effort or human time",
                               "Finite ideal digital family; no physical, silicon or universal novelty conclusion"])
    save = lambda: write(output / "report.json", report)
    save()
    started = time.monotonic()
    try:
        names = sorted(set((*SOURCES, *EXTRA, *FROZEN, *DETACHED)))
        report["implementation_commit"] = frozen_sources(names)
        report["input_sha256"] = before = hashes(names)
        contracts = read(ROOT / FROZEN[1])["contracts"]
        report["firmware_changes"] = {}
        for old, new in (("spi_original", "spi_reordered"), ("uart_original", "uart_checked_revision")):
            a, b = contracts[old], contracts[new]
            require(len(a["program"]) == len(b["program"]), "declared image length changed")
            require(exact({k: v for k, v in a.items() if k != "program"},
                          {k: v for k, v in b.items() if k != "program"}), "revision changes more than firmware")
            report["firmware_changes"][old + " -> " + new] = [dict(index=i, before=x, after=y)
                for i, (x, y) in enumerate(zip(a["program"], b["program"])) if x != y]
        tree = output / "detached"
        for name in DETACHED:
            target = tree / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        require(all(not (tree / name).exists() for name in OMITTED), "analyzer leaked into detached tree")
        report["detached_source_sha256"] = {name: file_hash(tree / name) for name in DETACHED}
        report["absent_from_detached_tree"] = list(OMITTED)
        compiler = ROOT / "build/tools/oss-cad-suite/bin/iverilog"
        extra = []
        if sys.platform == "darwin" and compiler.is_file():
            extra = ["--iverilog", str(compiler), "--icarus-bin-dir", str(compiler.parent.parent / "libexec")]
        report["python"] = sys.version.split()[0]
        all_exports = {}

        def consume(bundle, expected, label, okay=True):
            target = tree / "results" / label
            target.parent.mkdir(parents=True, exist_ok=True)
            path = tree / "inputs" / (label + ".json")
            write(path, bundle)
            command = [sys.executable, str(tree / "tools/replay_workflow_export.py"), "--bundle", str(path),
                       "--expected-contract-sha256", expected, "--output", str(target), *extra]
            code = execute(command, output / (label + ".log"), tree, (0,) if okay else (2,))
            result = read(target / "report.json")
            require(result["status"] == ("passed" if okay else "failed"), "consumer status differs")
            return result, target, code

        for name, contract in contracts.items():
            print(name + ": producing both exports, then replaying in the detached tree", flush=True)
            local = output / name
            local.mkdir()
            path = local / "contract.json"
            write(path, contract)
            execute([sys.executable, str(ROOT / "tools/check_program_timing.py"), "--contract", str(path),
                     "--output-dir", str(local / "candidate")], local / "candidate.log", ROOT, (0, 1))
            execute([sys.executable, str(ROOT / "tools/conventional_timing_workflow.py"), "--contract", str(path),
                     "--output", str(local / "conventional.json")], local / "conventional.log", ROOT)
            candidate, baseline = read(local / "candidate/bundle.json"), read(local / "conventional.json")
            all_exports[name] = dict(candidate=candidate, conventional=baseline)
            row = report["programs"][name] = dict(contract_sha256=digest(contract), workflows={})
            actual = {}
            for workflow, bundle in all_exports[name].items():
                result, target, _ = consume(bundle, digest(contract), name + "-" + workflow)
                require(result["reason"] == "complete", "consumer lacks completion")
                actual[workflow] = read(target / "rtl-metrics.json")
                row["workflows"][workflow] = dict(cases=len(bundle["cases"]), consumer=result)
                save()
            row["agreement"] = audit_rows(contract, baseline, candidate, actual["conventional"])
            indexed = {r["id"]: r for r in actual["conventional"]["cases"]}
            fields = SPI_FIELDS if contract["protocol"] == "spi_echo" else UART_FIELDS
            for measured in actual["candidate"]["cases"]:
                require(exact({k: measured[k] for k in fields}, {k: indexed[measured["id"]][k] for k in fields}),
                        "separate candidate/baseline RTL runs disagree")
            require(hashes(names) == before, "implementation changed between firmware revisions")
            save()
        for workflow, bundle in all_exports["spi_original"].items():
            print(workflow + ": checking stale and falsified evidence controls", flush=True)
            stale, target, _ = consume(bundle, digest(contracts["spi_reordered"]), workflow + "-stale", False)
            require(stale["reason"] == "identity" and not (target / "results.xml").exists(), "stale control ran or passed")
            altered = deepcopy(bundle)
            case = altered["cases"][0]
            original = case["expected"]["setup_units"][:]
            case["expected"]["setup_units"][0] += 1
            altered["cases_sha256"] = digest(altered["cases"])
            if "analysis" in altered:
                for row in altered["analysis"]["rows"]:
                    witness = row["counterexample"]
                    if witness and identity(contracts["spi_original"], witness) == identity(contracts["spi_original"], case):
                        witness["expected"]["setup_units"][0] += 1
                altered["analysis_sha256"] = digest(altered["analysis"])
            changed, _, _ = consume(altered, digest(contracts["spi_original"]), workflow + "-altered", False)
            require(changed["reason"] == "observation_mismatch", "altered prediction not rejected by measurement")
            require(any(m["id"] == case["id"] and m["field"] == "setup_units"
                        and exact(m["actual"], original) and exact(m["expected"], case["expected"]["setup_units"])
                        for m in changed["mismatches"]), "altered control lacks exact expected discrepancy")
            report["controls"][workflow] = dict(stale=stale, altered_prediction=changed)
            save()
        require(hashes(names) == before, "source changed")
        require(all(file_hash(tree / n) == h for n, h in report["detached_source_sha256"].items()), "consumer tree changed")
        require(all(not (tree / n).exists() for n in OMITTED), "analyzer appeared in detached tree")
        report.update(status="passed", decision="reject_distinct_orchestration_requirement",
                      sources_unchanged=True, per_revision_code_edits=dict(candidate=0, conventional=0),
                      complete_conventional_rtl_cases=sum(p["agreement"]["complete_cases"] for p in report["programs"].values()),
                      candidate_rtl_cases=sum(p["workflows"]["candidate"]["cases"] for p in report["programs"].values()))
    except Exception as error:
        report.update(status="failed", decision="unresolved", error=f"{type(error).__name__}: {error}")
    report["elapsed_seconds_diagnostic_only"] = round(time.monotonic() - started, 3)
    report["artifact_sha256"] = {str(p.relative_to(output)): file_hash(p) for p in sorted(output.rglob("*"))
                                if p.is_file() and p != output / "report.json"}
    save()
    print(json.dumps(dict(status=report["status"], decision=report["decision"], report=str(output / "report.json"))))
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
