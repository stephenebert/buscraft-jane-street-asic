#!/usr/bin/env python3
"""Adversarial audit checks against an explicit completed digital experiment.

Never opens USB or runs hardware. The original experiment is read-only; CLI
mutations use temporary copies. A fresh output receipt binds every input hash,
checker source and outcome. This is consistency checking, not attestation.
"""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import audit_rtl_capture as A


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def json_sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def trace_copy(trace):
    # Large immutable pad/controller histories are shared. Every field that a
    # mutation changes is independently copied; original parsed objects survive.
    result = dict(trace)
    for key in ("spec", "report", "events", "irq_edges", "controller_results"):
        result[key] = copy.deepcopy(trace[key])
    return result


def corrupt_data_bit(raw):
    """Change INTCAPA's 0x01 to 0x81 while retaining valid bus framing."""
    samples = bytearray(raw)
    segments = A.D.decode_i2c(samples, 100)["segments"]
    read = next(segments[i+1] for i, s in enumerate(segments[:-1])
                if s["direction"] == "write" and s["bytes"][1]["value"] == 16)
    first = read["bytes"][1]["data_samples"][0]
    # Set SDA while SCL is already low, retain it throughout the first high,
    # then restore it after the next fall. No START/STOP or simultaneous edges.
    start = first - 1
    while start > 0 and not(samples[start-1] & 2):
        start -= 1
    start += 1
    end = first + 1
    while samples[end] & 2:
        end += 1
    end += 1
    for index in range(start, end):
        samples[index] |= 1
    decoded = A.D.decode_i2c(samples, 100)
    if not decoded["valid"]:
        raise RuntimeError("Test failed to construct valid corrupt-data waveform")
    if decoded["segments"][segments.index(read)]["bytes"][1]["value"] != 129:
        raise RuntimeError("Corruption did not produce intended 0x81 byte")
    return bytes(samples)


def run(experiment, output):
    experiment, output = experiment.resolve(), output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    report = dict(schema="mcp23017-recorder-audit-tests-v1", status="failed",
                  scope="Synthetic mutations of recorded public-wrapper simulation; no physical ports or measurements.",
                  physical_measurement=False, experiment=str(experiment), checks=[],
                  sources={p.name: sha(p) for p in (Path(__file__), HERE/"audit_rtl_capture.py", HERE/"decode_capture.py")})
    try:
        source_report = json.loads((experiment/"report.json").read_text())
        report["experiment_report_sha256"] = sha(experiment/"report.json")
        report["artifact_sha256"] = source_report["artifact_sha256"]
        report["source_sha256"] = source_report["source_sha256"]
        traces = {name: json.loads((experiment/(name+".json")).read_text()) for name in A.EXPECTED_CASES}
        raw = {name: (experiment/(name+".raw")).read_bytes() for name in A.EXPECTED_CASES}

        def cli(label, directory, expected=None):
            receipt = output/(label+".json")
            process = subprocess.run([sys.executable, str(HERE/"audit_rtl_capture.py"),
                                      "--experiment", str(directory), "--output", str(receipt)],
                                     capture_output=True, text=True, timeout=30)
            log = output/(label+".log")
            log.write_text(process.stdout + process.stderr)
            result = json.loads(receipt.read_text()) if receipt.exists() else {}
            good = (process.returncode == 0 and result.get("status") == "passed") if expected is None else (
                process.returncode != 0 and result.get("status") == "failed" and expected in result.get("error", ""))
            report["checks"].append(dict(name=label, expected="accept" if expected is None else "reject",
                passed=good, error=result.get("error"), expected_error=expected, exit_code=process.returncode,
                receipt_sha256=sha(receipt) if receipt.exists() else None, log_sha256=sha(log)))
            if not good:
                raise AssertionError("Unexpected CLI audit outcome: " + label)

        # Gate all mutation tests on the genuine completed artifact passing the
        # full current auditor, including source/artifact inventories.
        cli("original", experiment)
        for name, trace in traces.items():
            result = A.fault(trace, raw[name]) if "error" in trace["spec"] else A.normal(trace, raw[name])
            report["checks"].append(dict(name="positive_"+name, expected="accept", passed=True,
                trace_sha256=sha(experiment/(name+".json")), raw_sha256=hashlib.sha256(raw[name]).hexdigest(), result=result))

        def rejected(label, case, mutate_trace=None, mutate_raw=None, expected=""):
            changed = trace_copy(traces[case])
            payload = raw[case]
            if mutate_trace:
                mutate_trace(changed)
            if mutate_raw:
                payload = mutate_raw(payload)
            item = dict(name=label, case=case, expected="reject", passed=False,
                        mutated_trace_sha256=json_sha(changed), mutated_raw_sha256=hashlib.sha256(payload).hexdigest())
            report["checks"].append(item)
            try:
                if "error" in changed["spec"]:
                    A.fault(changed, payload)
                else:
                    A.normal(changed, payload)
            except ValueError as exc:
                item.update(error=str(exc), expected_error=expected, passed=expected in str(exc))
            if not item["passed"]:
                raise AssertionError("Mutant was accepted or rejected for wrong reason: " + label)

        for case in ("stale_paired", "stale_single", "capture_loss", "stopped_host"):
            rejected(case+"_extra_notification", case,
                     lambda t:t["report"]["controller"].update(delivered=99),
                     expected="fabricated completion/notification")
            rejected(case+"_extra_commit", case,
                     lambda t:t["report"]["host"].update(commits=99), expected="unexpected completed effects")
            rejected(case+"_early_reset", case,
                     mutate_raw=lambda data:data[:10]+bytes([data[10]&~128])+data[11:],
                     expected="Reset preceded recorded abort")
            if case != "stopped_host":
                rejected(case+"_early_irq_clear", case,
                         mutate_raw=lambda data:data[:10]+bytes([data[10]|32])+data[11:],
                         expected="IRQ cleared before failure refusal")
        rejected("ack_timeout_fabricated_controller", "ack_timeout",
                 lambda t:t["report"].update(controller={"delivered":99}), expected="must not invent a controller")
        rejected("ack_timeout_extra_commit", "ack_timeout",
                 lambda t:t["report"]["host"].update(commits=99), expected="reports completed work")
        rejected("ack_timeout_fabricated_capture", "ack_timeout", mutate_raw=lambda _:b"\xff",
                 expected="must not invent a controller run or capture")
        rejected("stopped_host_missing_watchdog", "stopped_host",
                 lambda t:t.update(watchdog_cycle=None), expected="watchdog did not precede")
        rejected("stale_wrong_continuation", "stale_paired",
                 lambda t:t["report"]["controller"].update(read_count=2), expected="Wrong controller continuation")
        rejected("stale_disputed_launch", "stale_paired",
                 lambda t:t["events"].append(dict(kind=6, value=123, rtl_cycle=99999, cycle=99999, pads=1)),
                 expected="granted or launched an uncommitted disputed byte")
        rejected("capture_loss_disputed_commit", "capture_loss",
                 lambda t:t["events"].append(dict(kind=9, value=123, rtl_cycle=99999, cycle=99999, pads=1)),
                 expected="committed a disputed byte")
        rejected("normal_wrong_reply_bytes", "old_clear_paired",
                 lambda t:t["controller_results"][1].update(bytes=[129,0]), expected="Wire/controller bytes differ")
        rejected("normal_corrupt_wire_intcapa", "old_clear_paired", mutate_raw=corrupt_data_bit,
                 expected="Returned bytes differ from the bounded input/capture/IRQ state")
        rejected("normal_wrong_register", "old_clear_paired",
                 lambda t:t["controller_results"][1].update(register=18), expected="Wire/controller bytes differ")
        rejected("normal_wrong_irq_summary", "old_clear_paired",
                 lambda t:t["report"]["controller"].update(final_irq=1), expected="Controller summary disagrees")
        rejected("normal_extra_notification", "old_clear_paired",
                 lambda t:t["report"]["controller"].update(delivered=99), expected="Controller summary disagrees")
        rejected("normal_extra_commit", "old_clear_paired",
                 lambda t:t["report"]["host"].update(commits=99), expected="Host summary disagrees")

        def manifest_mutant(label, change, expected):
            # Independent copy, not symlinks or shared writable hardlinks.
            with tempfile.TemporaryDirectory(prefix="mcp-audit-mutant-") as folder:
                directory = Path(folder)/"experiment"
                shutil.copytree(experiment, directory)
                document = copy.deepcopy(source_report)
                change(document, directory)
                write_json(directory/"report.json", document)
                before = sha(directory/"report.json")
                cli(label, directory, expected)
                report["checks"][-1]["mutated_report_sha256"] = before

        manifest_mutant("empty_artifact_inventory", lambda r,d:r.update(artifact_sha256={}), "Unbound consumed artifacts")
        manifest_mutant("omitted_case_raw_hash", lambda r,d:r["artifact_sha256"].pop("stale_paired.raw"), "Unbound consumed artifacts")
        manifest_mutant("empty_source_inventory", lambda r,d:r.update(source_sha256={}), "Missing or changed source inventory")
        manifest_mutant("omitted_source_hash", lambda r,d:r["source_sha256"].pop(A.REQUIRED_SOURCES[0]), "Missing or changed source inventory")
        manifest_mutant("missing_fault_case", lambda r,d:r["metrics"]["cases"].pop(8), "Unexpected matrix")
        manifest_mutant("renamed_case_substitution", lambda r,d:r["metrics"]["cases"][8].update(id="additional_normal_case"), "Unexpected matrix")
        manifest_mutant("metric_summary_mismatch", lambda r,d:r["metrics"]["cases"][0]["report"]["host"].update(commits=99), "Metric and trace reports disagree")

        def wrong_spec(r, directory):
            target = directory/"stale_paired.json"
            trace = json.loads(target.read_text()); trace["spec"]["stale"] = 0; write_json(target, trace)
            r["artifact_sha256"][target.name] = sha(target)
        manifest_mutant("changed_frozen_spec", wrong_spec, "Trace specification or internal error")

        def source_changed(r, directory):
            name = A.REQUIRED_SOURCES[0]; target = directory/"source"/name
            target.write_bytes(target.read_bytes()+b"\n# test mutation\n")
            r["artifact_sha256"]["source/"+name] = sha(target)
        manifest_mutant("source_snapshot_mismatch", source_changed, "Source snapshot changed")
        manifest_mutant("artifact_path_escape", lambda r,d:r["artifact_sha256"].update({"../escape": "0"*64}), "Artifact path escape")

        # Verify the original still has the exact initial bytes after every
        # temporary mutation, and checker source did not change mid-audit.
        if sha(experiment/"report.json") != report["experiment_report_sha256"]:
            raise AssertionError("Original report changed during tests")
        for name, expected in report["artifact_sha256"].items():
            if sha(experiment/name) != expected:
                raise AssertionError("Original artifact changed: "+name)
        for name, expected in report["sources"].items():
            if sha(HERE/name) != expected:
                raise AssertionError("Test/checker source changed: "+name)
        report.update(status="passed", total_checks=len(report["checks"]),
                      positive_checks=sum(c["expected"]=="accept" for c in report["checks"]),
                      rejection_checks=sum(c["expected"]=="reject" for c in report["checks"]))
    except Exception as exc:
        report["error"] = str(exc)
    finally:
        write_json(output/"tests.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.experiment, args.output)
    print(report["status"], args.output/"tests.json", report.get("error", ""))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
