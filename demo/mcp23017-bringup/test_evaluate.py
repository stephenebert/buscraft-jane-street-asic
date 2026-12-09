#!/usr/bin/env python3
"""Offline adversarial tests of evaluate_trial, using an explicit saved RTL run.

No serial ports are opened. These are SYNTHETIC ACQUISITION TRANSCRIPTS, not
board recordings: their waveform prefix and host events come from the saved
digital wrapper run; the saved native controller library replays its observed
read bytes/IRQ values. Serial banners, SDK transport bookkeeping and a constant
post-recording tail are synthetic fixtures. Every consumed input is hash-bound.

The real evaluator CLI must accept completed cases and reject the deliberately
corrupted records. A passed test suite confers no physical qualification.
"""
from __future__ import annotations

import argparse
import copy
import ctypes as C
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import zlib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import decode_capture as D

CASE_MAP = {
    "old_clear_paired": "old_clear", "old_clear_single": "old_fixed_clear",
    "old_preserve_paired": "old_preserve", "old_preserve_single": "old_fixed_preserve",
    "fixed_clear_paired": "fixed_clear", "fixed_clear_single": "fixed_fixed_clear",
    "fixed_preserve_paired": "fixed_preserve", "fixed_preserve_single": "fixed_fixed_preserve",
    "no_dump": "old_no_dump", "fixed_no_dump": "fixed_no_dump",
    "old_no_event": "old_no_event", "no_event": "fixed_no_event",
    "stale_paired": "stale", "stopped_host": "stopped",
}
SOURCES = ("test_evaluate.py", "evaluate_trial.py", "decode_capture.py", "collect.py", "cases.json")
SCOPE = {
    "origin": "synthetic_acquisition_transcripts_from_recorded_digital_wrapper_run",
    "physical_acquisition": False, "usb_opened": False,
    "preserved": "Recorded waveform prefix, host events, source-port returned bytes/IRQ outcomes.",
    "native_replay": "Hash-bound saved native controller library supplies source lock, phase and dump fields.",
    "synthetic": ["Serial identity/arming/framing", "SDK transport bookkeeping and elapsed counters",
                  "Measurement header/cleanup fields", "Constant final-sample padding to the recorder's fixed frame length"],
    "limits": "Tests the offline evaluator, not Pico SDK execution, electrical behavior, clock accuracy or USB acquisition.",
}


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    with Path(path).open("x") as stream:
        json.dump(value, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")


def line(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode() + b"\n"


class Read(C.Structure):
    _fields_ = [("reg", C.c_uint8), ("phase", C.c_uint8), ("bytes", C.c_uint8 * 2),
                ("transport_result", C.c_int), ("irq_before", C.c_int),
                ("irq_after", C.c_int), ("complete", C.c_bool)]


class Result(C.Structure):
    _fields_ = [("fixed", C.c_bool), ("dump", C.c_bool), ("event_expected", C.c_bool),
                ("complete", C.c_bool), ("error", C.c_int), ("delivered", C.c_uint),
                ("read_count", C.c_uint), ("initial_irq", C.c_int), ("after_dump_irq", C.c_int),
                ("final_irq", C.c_int), ("lock_held", C.c_int * 3),
                ("lock_acquisitions", C.c_int * 3), ("lock_releases", C.c_int * 3),
                ("dump_count", C.c_size_t), ("dump_bytes", C.c_char * 128), ("reads", Read * 8)]


ReadFn = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_uint8, C.POINTER(C.c_uint8))
IrqFn = C.CFUNCTYPE(C.c_int, C.c_void_p)


class Hal(C.Structure):
    _fields_ = [("context", C.c_void_p), ("read16", ReadFn), ("irq_pending", IrqFn)]


def replay_controller(library, trace, case):
    """Replay saved observed wire responses, never synthesize a register model."""
    rows = trace["controller_results"]
    state = {"index": 0, "pending": trace["report"]["controller"]["initial_irq"], "errors": []}

    @ReadFn
    def read(_context, register, data):
        index = state["index"]
        state["index"] += 1
        if index >= len(rows):
            # Saved fault runs contain an unsuccessful wire operation with no
            # returned byte pair. The bounded port must keep it incomplete.
            return -1
        row = rows[index]
        if row["register"] != register:
            state["errors"].append("Native replay requested another register")
            return -1
        data[0], data[1] = row["bytes"]
        state["pending"] = row["irq_pending"]
        return 0

    @IrqFn
    def irq(_context):
        return state["pending"]

    library.mcp_controller_run.argtypes = [C.POINTER(Hal), C.c_bool, C.c_bool, C.c_bool, C.POINTER(Result)]
    library.mcp_controller_run.restype = C.c_bool
    hal, result = Hal(None, read, irq), Result()
    returned = library.mcp_controller_run(C.byref(hal), case["fixed"], case["dump"], case["event"], C.byref(result))
    require(not state["errors"], str(state["errors"]))
    require(returned == result.complete and state["index"] == result.read_count, "Native replay completion/read count mismatch")
    saved = trace["report"]["controller"]
    for name in ("error", "delivered", "read_count", "initial_irq", "after_dump_irq", "final_irq", "complete"):
        require(getattr(result, name) == saved[name], "Native replay differs from saved controller: " + name)
    require(result.error in (0, 3), "Only complete/transport-fault saved runs are supported")
    return dict(role="controller", fixed=int(result.fixed), dump=int(result.dump),
                event_expected=int(result.event_expected), workload_complete=bool(result.complete),
                workload_error="none" if result.error == 0 else "transport", delivered=result.delivered,
                initial_irq=result.initial_irq, after_dump_irq=result.after_dump_irq, final_irq=result.final_irq,
                lock_held=list(result.lock_held), lock_acquisitions=list(result.lock_acquisitions),
                lock_releases=list(result.lock_releases),
                dump_hex=bytes(result.dump_bytes)[:result.dump_count].hex(),
                reads=[dict(register=r.reg, phase=r.phase, bytes=list(r.bytes), complete=bool(r.complete),
                            transport_result=r.transport_result, irq_before=r.irq_before, irq_after=r.irq_after)
                       for r in result.reads[:result.read_count]])


def fixture(trace, raw, case_id, case, library):
    require(0 < len(raw) <= 160000, "Saved recorder waveform has an invalid length")
    controller = replay_controller(library, trace, case)
    h = trace["report"]["host"]
    require(h["error"] == {"ok": 0, "session": 9, "timeout": 2}[case["expected_host_error"]], "Unexpected saved host error")
    require(h["model_error"] == {"ok": 0, "stale": 3}[case["expected_model_error"]], "Unexpected saved model error")
    host = dict(role="host", transport_ok=h["error"] == 0, error=case["expected_host_error"],
                model_error=case["expected_model_error"], transfers=h["transfers"], decisions=h["decisions"],
                commits=h["commits"], pending=bool(h["pending"]), generation=h["generation"],
                elapsed_us=h["elapsed_us"], captured_words=(h["samples"] + 15) // 16,
                capture_loss=0, event_overflow=False)
    # Counter values deliberately carry no SDK timing evidence. They merely
    # make a bounded, internally consistent envelope for testing the parser.
    transport = dict(role="controller_transport", trigger_seen=True, trigger_wait_us=100,
                     release_elapsed_us=1000, done_elapsed_us=1001, case_budget_ok=True,
                     released_levels_sda_bit0_scl_bit1=3,
                     terminal_phase="completed_read" if controller["workload_complete"] else "read_timeout",
                     io=[dict(register=r["register"], pointer_called=True, pointer_ret=1,
                              read_called=True, read_ret=2 if r["complete"] else -1,
                              stop_seen=r["complete"], bytes=r["bytes"][:],
                              begin_us=10 + n * 100, end_us=90 + n * 100)
                         for n, r in enumerate(controller["reads"])])
    payload = raw + raw[-1:] * (160000 - len(raw))
    header = dict(format="mcp23017-measurement-v1", profile="recorder8", **D.PROFILES["recorder8"],
                  status="complete", complete=True, overflow=False, loss_flags=0,
                  clock_measured=False, trigger_edge_recorded=False,
                  sys_hz=120000000, instructions_per_sample=2, input_sync_stages=2,
                  packing="u32le-lsb-first", cleanup_gpio_levels=0, cleanup_gpio_oe=0,
                  channel_order=list(D.CHANNELS), crc32="%08x" % (zlib.crc32(payload) & 0xffffffff))
    rises = [i for i in range(1, len(payload)) if payload[i] & 8 and not payload[i-1] & 8]
    periods = [b-a for a, b in zip(rises, rises[1:])]
    header["probe_ratio"] = dict(period_count=len(periods), period_sum_samples=sum(periods),
                                 min_period_samples=min(periods, default=0), max_period_samples=max(periods, default=0),
                                 nominal_hz_numerator=10000000 * len(periods), nominal_hz_denominator=sum(periods))
    return dict(case_id=case_id, case=copy.deepcopy(case), host=host, controller=controller,
                transport=transport, events=[{k: e[k] for k in ("kind", "cycle", "value")} for e in trace["events"]],
                header=header, payload=payload, recorded_prefix_bytes=len(raw))


def banners(case):
    return {
        "host": ("MCP23017_HOST_PREPARATION policy=%d mask=%d decision_us=%d stale=%d event=%d stall_us=%d "
                 "sample_hz=20000000 physical_timing_verified=0\n" %
                 tuple(case[k] for k in ("policy", "mask", "decision_us", "stale", "event", "stall_us"))).encode(),
        "controller": ("MCP23017_CONTROLLER fixed=%d dump=%d event=%d clk_sys=120000000 bus_hz=100000 "
                       "trigger=GP2 done=GP3 sda=GP4 scl=GP5 irq=GP6 io_budget_us=13000 "
                       "case_budget_us=14000 inter_transfer_gap_us=100 source_port=1 full_linux=0\n" %
                       tuple(case[k] for k in ("fixed", "dump", "event"))).encode(),
        "recorder": b"MCP23017_MEASUREMENT_PREPARATION profile=recorder8 sample_hz=10000000 sample_bits=8 sample_base_gpio=0 trigger_gpio=2 words=40000\n",
    }


def write_acquisition(path, f, *, summary=None):
    path.mkdir()
    banner = banners(f["case"])
    events = b"".join(("event kind=%d cycle=%d value=%d\n" % (e["kind"], e["cycle"], e["value"])).encode() for e in f["events"])
    raw = {
        "host": banner["host"] + line(f["host"]) + events + ("END mcp23017-host-v1 events=%d\n" % len(f["events"])).encode(),
        "controller": banner["controller"] + b"READY mcp23017-controller actual_baud=100000; observe GP2 LOW then HIGH within 30s\n" +
                      line(f["controller"]) + line(f["transport"]) + b"END mcp23017-controller-v1\n",
        "recorder": banner["recorder"] + b"ARMED mcp23017-measurement-v1\n" + line(f["header"]) +
                    f["payload"] + b"\nEND mcp23017-measurement-v1\n",
    }
    for role, value in raw.items():
        (path / (role + ".raw")).write_bytes(value)
    good = f if summary is None else summary
    save(path / "report.json", dict(schema="mcp23017-bringup-acquisition-v1", status="collected", acquisition_ok=True,
         synthetic_test_fixture=True, provenance=SCOPE, case_id=f["case_id"], case=f["case"],
         recorded_prefix_bytes=f["recorded_prefix_bytes"], physical_acceptance_verified=False,
         streams={role: dict(path=role + ".raw", bytes=len(raw[role]), sha256=sha(path / (role + ".raw")),
                             result=good[role] if role != "recorder" else None,
                             transport_result=good["transport"] if role == "controller" else None,
                             events=good["events"] if role == "host" else [])
                  for role in raw}))


def event(f, kind):
    return next(e for e in f["events"] if e["kind"] == kind)


def mutate(f, name):
    """One concrete contradiction per mutation, except intentional promotions."""
    if name in ("controller_bytes", "summary_cannot_hide_wrong_raw_bytes"):
        f["controller"]["reads"][0]["bytes"][0] ^= 1
        f["transport"]["io"][0]["bytes"][0] ^= 1
    elif name == "notification":
        f["controller"]["delivered"] ^= 1
    elif name == "phase":
        f["controller"]["reads"][0]["phase"] = 2
    elif name in ("false_commit", "false_grant", "false_launch"):
        event(f, {"false_commit": 9, "false_grant": 5, "false_launch": 6}[name])["value"] ^= 1
    elif name == "unbalanced_lock":
        f["controller"]["lock_releases"][0] += 1
    elif name == "held_lock":
        f["controller"]["lock_held"][0] = 1
    elif name == "zero_lock_counts":
        f["controller"]["lock_acquisitions"] = [0, 0, 0]
        f["controller"]["lock_releases"] = [0, 0, 0]
    elif name in ("initial_irq", "after_dump_irq"):
        f["controller"][name] ^= 1
    elif name == "read_irq_before":
        f["controller"]["reads"][0]["irq_before"] ^= 1
    elif name == "read_irq_after":
        f["controller"]["reads"][1]["irq_after"] ^= 1
    elif name == "wrong_dump_hex":
        f["controller"]["dump_hex"] = "0000"
    elif name == "wrong_probe_ratio":
        f["header"]["probe_ratio"]["period_count"] += 1
    elif name == "capture_loss":
        f["host"]["capture_loss"] = 1
    elif name == "event_overflow":
        f["host"]["event_overflow"] = True
    elif name == "grant_after_launch":
        a = f["events"].index(event(f, 5)); b = f["events"].index(event(f, 6))
        f["events"][a], f["events"][b] = f["events"][b], f["events"][a]
    elif name == "missing_proposal":
        f["events"].remove(event(f, 4))
    elif name == "repeated_grant_without_proposal":
        f["events"].insert(f["events"].index(event(f, 6)), copy.deepcopy(event(f, 5)))
    elif name == "grant_timestamp_after_launch":
        event(f, 5)["cycle"] = event(f, 6)["cycle"] + 1
    elif name == "commit_before_launch":
        event(f, 9)["cycle"] = event(f, 6)["cycle"] - 1
    elif name == "proposal_before_previous_commit":
        [e for e in f["events"] if e["kind"] == 4][1]["cycle"] = 0
    elif name == "done_before_effects":
        done = event(f, 11)
        f["events"].remove(done)
        f["events"].insert(0, done)
    elif name == "missing_done":
        f["events"].remove(event(f, 11))
    elif name == "transport_missing_stop":
        f["transport"]["io"][0]["stop_seen"] = False
    elif name == "frozen_case_changed":
        f["case"]["expected_delivered"] ^= 1
    else:
        require(name == "changed_raw_hash", "Unknown mutation: " + name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root, out = args.experiment.resolve(), args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    before = {name: sha(HERE / name) for name in SOURCES}
    report = dict(schema="mcp23017-evaluator-adversarial-tests-v1", status="failed", scope=SCOPE,
                  source_sha256=before, experiment=str(root), inputs={}, checks=[])
    try:
        run = json.loads((root / "report.json").read_text())
        require(run["schema"] == "mcp23017-portable-board-host-rtl-v1" and run["status"] == "passed", "Require a completed saved wrapper experiment")
        report["experiment_report_sha256"] = sha(root / "report.json")
        needed = {"libmcp_host.so", "metrics.json"} | {name + ext for name in CASE_MAP for ext in (".json", ".raw")}
        for name in sorted(needed):
            path = (root / name).resolve()
            require(path.is_relative_to(root), "Input path escape")
            actual = sha(path)
            require(run["artifact_sha256"].get(name) == actual, "Changed or unbound saved input: " + name)
            report["inputs"][name] = actual
        for name in SOURCES:
            target = out / "source" / name
            target.parent.mkdir(exist_ok=True)
            target.write_bytes((HERE / name).read_bytes())
        library = C.CDLL(str(root / "libmcp_host.so"))
        cases = json.loads((HERE / "cases.json").read_text())["cases"]
        metrics = json.loads((root / "metrics.json").read_text())
        saved_metrics = {row["id"]: row for row in metrics["cases"]}
        fixtures = {}
        for trace_id, case_id in CASE_MAP.items():
            trace = json.loads((root / (trace_id + ".json")).read_text())
            require(trace["spec"]["id"] == trace_id and not trace["errors"], "Wrong/failed saved trace")
            require(saved_metrics[trace_id]["passed"] is True and saved_metrics[trace_id]["report"] == trace["report"], "Saved metrics disagree with trace")
            f = fixture(trace, (root / (trace_id + ".raw")).read_bytes(), case_id, cases[case_id], library)
            fixtures[case_id] = f
            replay = out / "native-replay"
            replay.mkdir(exist_ok=True)
            save(replay / (case_id + ".json"), dict(synthetic_transport_fixture=False, native_replay_of_saved_observations=True,
                                                  trace_sha256=report["inputs"][trace_id + ".json"], controller=f["controller"]))

        def check(name, f, accept, *, summary=None, after_write=None, error_contains=None):
            destination = out / name
            write_acquisition(destination, f, summary=summary)
            if after_write:
                after_write(destination)
            command = [sys.executable, str(HERE / "evaluate_trial.py"), "--input", str(destination),
                       "--output", str(destination / "evaluation.json")]
            result = subprocess.run(command, capture_output=True, text=True, timeout=30)
            (destination / "stdout.txt").write_text(result.stdout)
            (destination / "stderr.txt").write_text(result.stderr)
            evaluation = json.loads((destination / "evaluation.json").read_text())
            status = evaluation["status"]
            passed = result.returncode == (0 if accept else 1) and status == ("passed_recorded_functional_checks" if accept else "rejected")
            passed = passed and evaluation["physical_acceptance_verified"] is False
            if accept:
                passed = passed and evaluation.get("timing_qualification_complete") is False
            if error_contains is not None:
                passed = passed and error_contains in evaluation.get("error", "")
            record = dict(id=name, expected="accept_functional_only" if accept else "reject", passed=passed,
                          returncode=result.returncode, status=status, error=evaluation.get("error"), command=command,
                          acquisition_sha256=sha(destination / "report.json"), evaluation_sha256=sha(destination / "evaluation.json"))
            report["checks"].append(record)
            print(("PASS " if passed else "FAIL ") + name + (": " + str(record["error"]) if not accept else ""), flush=True)

        for case_id, f in fixtures.items():
            fault = f["case"]["expected_host_error"] != "ok"
            check(("fault_" if fault else "completed_") + case_id, f, not fault,
                  error_contains="Fault captures require" if fault else None)
        original = fixtures["old_clear"]
        mutations = ("controller_bytes", "notification", "phase", "false_commit", "false_grant", "false_launch",
                     "unbalanced_lock", "held_lock", "zero_lock_counts", "initial_irq", "after_dump_irq",
                     "read_irq_before", "read_irq_after", "wrong_dump_hex", "wrong_probe_ratio",
                     "capture_loss", "event_overflow", "grant_after_launch",
                     "missing_proposal", "repeated_grant_without_proposal", "grant_timestamp_after_launch",
                     "commit_before_launch", "proposal_before_previous_commit", "done_before_effects",
                     "missing_done", "transport_missing_stop", "frozen_case_changed",
                     "changed_raw_hash", "summary_cannot_hide_wrong_raw_bytes")
        for name in mutations:
            changed = copy.deepcopy(original)
            mutate(changed, name)
            callback = None
            if name == "changed_raw_hash":
                def callback(destination):
                    with (destination / "host.raw").open("ab") as stream:
                        stream.write(b"\n")
            check("reject_" + name, changed, False, summary=original, after_write=callback)
        # A forged success summary cannot upgrade genuine fault transcript
        # bytes. Conversely, raw good records remain the evaluator's authority
        # if the acquisition's redundant summaries are merely corrupted.
        for case_id in ("stale", "stopped"):
            check("reject_fault_summary_promotion_" + case_id, fixtures[case_id], False, summary=original,
                  error_contains="Fault captures require")
        wrong_summary = copy.deepcopy(original)
        wrong_summary["controller"]["delivered"] ^= 1
        wrong_summary["host"]["transport_ok"] = False
        check("good_raw_outweighs_wrong_summary", original, True, summary=wrong_summary)
        require(before == {name: sha(HERE / name) for name in SOURCES}, "Evaluator/test inputs changed during this run")
        require(report["experiment_report_sha256"] == sha(root / "report.json") and
                report["inputs"] == {name: sha(root / name) for name in report["inputs"]}, "Saved experiment inputs changed during this run")
        report["status"] = "passed" if all(row["passed"] for row in report["checks"]) else "failed"
        report["passed_checks"] = sum(row["passed"] for row in report["checks"])
        report["total_checks"] = len(report["checks"])
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        report["artifact_sha256"] = {str(p.relative_to(out)): sha(p) for p in out.rglob("*") if p.is_file()}
        save(out / "report.json", report)
    print(report["status"], out / "report.json")
    return int(report["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
