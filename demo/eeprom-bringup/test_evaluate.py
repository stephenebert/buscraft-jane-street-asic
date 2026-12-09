#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Synthetic acquisition-to-evaluator checks. No USB, board or RTL execution.

The generated timing scenarios exercise acceptance rules; they are not RP2040
execution traces. Real collector parsing, framing and decoding remain in use.
Every artifact says synthetic, and a passing result must never claim hardware
success. --output must name a fresh directory; evidence is preserved on failure.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import collect
import evaluate_trial
from measurement_test import make_export
from test_collect import Rig, LIMITS, PORTS, line

CASES = json.loads((HERE / "cases.json").read_text())["cases"]
ORIGIN = "synthetic, not measured; evaluator mutation fixture"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Wave:
    """Nominal 10 MHz bus samples and separately described host log events."""
    def __init__(self):
        self.bus = [3] * 200
        self.events = []
        self.handshakes = []
        self.program_stop = None
        self.proposal = None

    @property
    def t(self):
        return len(self.bus)

    def level(self, sda, scl, count):
        if count < 0:
            raise ValueError("Synthetic waveform time moved backwards")
        self.bus.extend([sda | (scl << 1)] * count)

    def event(self, kind, value=0, sample=None, exact=False):
        # Boundaries are captured sample indices. Service records are rounded
        # to completed 16-sample host DMA words, as in the actual host C code.
        cycle = (self.t if sample is None else sample) * 2
        if not exact:
            cycle = max(0, cycle // 16 * 16 - 1)
        self.events.append(dict(kind=kind, cycle=cycle, value=value))

    def start(self, repeated=False, logged=True):
        if repeated:
            self.level(1, 0, 50)
            self.level(1, 1, 50)
        if logged:
            self.event(1, exact=True)
        self.level(0, 1, 50)
        self.level(0, 0, 25)

    def bits(self, value):
        for bit in [(value >> n) & 1 for n in range(7, -1, -1)]:
            self.level(bit, 0, 25)
            self.level(bit, 1, 50)
            self.level(bit, 0, 25)

    def reply(self, value, kind=1, decision_us=0, divergent=False):
        self.level(1, 0, 20)
        if divergent:
            self.proposal = self.t
        self.event(4, (kind << 8) | int(divergent))
        self.level(1, 0, decision_us * 10)
        self.event(5, value)
        self.level(1, 0, 100)
        self.event(6, value)
        # This fixture supplies a public command/ack pair for each launch.
        # It does not synthesize every loader command of the C implementation.
        self.handshakes.append((self.t, self.t + 5))

    def received(self, value, ack=0, decision_us=0, divergent=False, logged=True):
        self.bits(value)
        if logged:
            self.event(3, value)
            self.reply(ack, decision_us=decision_us, divergent=divergent)
        self.level(ack, 0, 25)
        self.level(ack, 1, 50)
        self.level(ack, 0, 25)

    def transmitted(self, value=202, logged_value=202):
        self.reply(logged_value, kind=2)
        self.bits(value)
        self.level(1, 0, 25)
        self.level(1, 1, 50)
        self.level(1, 0, 25)
        self.event(7, 1)

    def stop(self, logged=True):
        self.level(0, 0, 50)
        self.level(0, 1, 50)
        at = self.t
        if logged:
            self.event(2, sample=at, exact=True)
        self.level(1, 1, 50)
        return at


def empty_attempt():
    return dict(pointer_called=0, pointer_ret=0, pointer_begin_us=0,
                pointer_end_us=0, read_called=0, read_ret=0, read_begin_us=0,
                read_end_us=0, byte=53, read_stop_seen=0)


def build_scenario(case_id, mutation=None):
    case = CASES[case_id]
    wave = Wave()
    wave.start()
    wave.received(160)
    wave.received(3)
    wave.received(202)
    program_stop = wave.stop()
    wave.program_stop = program_stop
    wave.level(1, 1, 1000)  # Declared >=100 us gap after programming STOP.
    first_begin = wave.t
    wave.start()
    attempts = [empty_attempt(), empty_attempt()]
    attempts[0].update(pointer_called=1, pointer_begin_us=first_begin // 10)
    fault = case_id in ("stale_choice", "stopped_host")
    is_busy = case_id in ("paired_busy", "fixed_busy", "busy_no_retry")
    hold = 2200 if mutation == "late_freshness" else case["decision_us"]
    if fault:
        # Receive the pending address, then stop servicing it before its ACK.
        wave.bits(162 if mutation == "fault_wrong_pending_address" else 160)
        wave.event(3, 160)
        wave.level(1, 0, 20)
        wave.proposal = wave.t
        wave.event(4, 257)
        if case_id == "stale_choice":
            reset = wave.t + 25000
            wave.level(1, 0, reset - wave.t)
            wave.event(8, 9, sample=reset)  # EH_SESSION in the unchanged host enum.
            # Reset releases the target stretch, permitting the controller's
            # NACK/STOP and its explicitly enabled one retry with no target.
            wave.level(1, 1, 50)
            wave.level(1, 0, 25)
            first_end = wave.stop(logged=False)
            attempts[0].update(pointer_ret=-1, pointer_end_us=(first_end + 50) // 10)
            wave.level(1, 1, 50000)
            retry_begin = wave.t
            wave.start(logged=False)
            wave.received(160, ack=1, logged=False)
            last_stop = wave.stop(logged=False)
            attempts[1].update(pointer_called=1, pointer_ret=-1,
                               pointer_begin_us=retry_begin // 10,
                               pointer_end_us=(last_stop + 50) // 10)
            n_attempts, retry_wait = 2, 5000
            done = wave.t + 10
        else:
            # The controller independently exhausts its 9 ms I/O budget.
            done = 90010
            release = 131000
            wave.level(1, 0, release - wave.t)
            wave.level(1, 1, 1)
            reset = wave.proposal + 140000
            wave.level(1, 1, reset - wave.t)
            wave.event(8, 2, sample=reset)
            attempts[0].update(pointer_ret=-2, pointer_end_us=9000)
            n_attempts, retry_wait = 1, 0
        success = False
    else:
        ack = 1 if is_busy else 0
        if mutation == "wrong_ack":
            ack ^= 1
        wave.received(160, ack=ack, decision_us=hold, divergent=case["mask"] == 3)
        if is_busy:
            first_end = wave.stop()
            attempts[0].update(pointer_ret=-1, pointer_end_us=(first_end + 50) // 10)
            if case["retry"]:
                retry_wait = 1000 if mutation == "retry_too_early" else 5000
                wave.level(1, 1, retry_wait * 10)
                retry_begin = wave.t
                wave.start()
                wave.received(160)
                attempts[1].update(pointer_called=1, pointer_begin_us=retry_begin // 10)
                target_attempt = attempts[1]
                n_attempts = 2
            else:
                target_attempt = None
                n_attempts, retry_wait = 1, 0
        else:
            target_attempt = attempts[0]
            n_attempts, retry_wait = 1, 0
        success = target_attempt is not None
        if success:
            wave.received(3)
            target_attempt.update(pointer_ret=1, pointer_end_us=wave.t // 10,
                                  read_called=1, read_begin_us=wave.t // 10)
            wave.start(repeated=True)
            wave.received(161)
            wave.transmitted(203 if mutation == "wrong_reply_byte" else 202)
            last_stop = wave.stop()
            # MASTER_ACK is CPU-observed; queued STOP carries its older wire
            # sample index. This legitimate nonmonotonic pair guards against
            # imposing a false global timestamp ordering on host event logs.
            master = next(e for e in reversed(wave.events) if e["kind"] == 7)
            master["cycle"] = ((last_stop * 2 + 32) // 16) * 16 - 1
            target_attempt.update(read_ret=1, byte=202, read_stop_seen=1,
                                  read_end_us=(last_stop + 50) // 10)
        done = wave.t + 10
        reset = done + 20
    if mutation == "premature_reset":
        reset = 6000
    if mutation == "duplicate_event":
        item = next(e for e in wave.events if e["kind"] == 7)
        wave.events.insert(wave.events.index(item) + 1, dict(item))
    if mutation == "grant_value_mismatch":
        next(e for e in wave.events if e["kind"] == 5)["value"] = 1
    if mutation == "grant_after_launch":
        grant = next(e for e in wave.events if e["kind"] == 5)
        launch = next(e for e in wave.events if e["kind"] == 6)
        grant["cycle"] = launch["cycle"] + 16
    if mutation == "fault_controller_claims_read":
        attempts[0].update(pointer_ret=1, read_called=1, read_ret=1, byte=202,
                           read_stop_seen=1, read_begin_us=1000, read_end_us=1100)
    if mutation == "late_ack":
        q, _ = wave.handshakes[0]
        wave.handshakes[0] = (q, q + 1015)
    if wave.t > 160000 or reset >= 160000:
        raise ValueError("Synthetic scenario exceeds capture window")
    wave.level(1, 1, 160000 - wave.t)
    req, ack = [0] * 160000, [0] * 160000
    level = 0
    for q, a in wave.handshakes:
        level ^= 1
        req[q:] = [level] * (160000 - q)
        ack[a:] = [level] * (160000 - a)
    ack[reset:] = [0] * (160000 - reset)  # Wrapper drives ACK low under reset.
    if mutation == "clock_ratio":
        probe_period = 11
    else:
        probe_period = 10
    data = bytes(pads | (int(i < reset) << 2) |
                 (int(i < reset and i % probe_period < probe_period // 2) << 3) |
                 (int(i >= done and mutation != "missing_done") << 4) |
                 (req[i] << 5) | (ack[i] << 6) | (int(i < reset) << 7)
                 for i, pads in enumerate(wave.bus))
    error = case["expected_host_error"]
    host = dict(role="host", transport_ok=error == "ok", error=error,
                model_error=case["expected_model_error"], commands=len(wave.handshakes),
                transfers=1 if fault else 3 if n_attempts == 2 else 2, nacks=int(is_busy),
                decisions=int(case["mask"] == 3), read_valid=success, read_byte=202 if success else 0,
                selected=case["policy"] if case["mask"] == 3 and not fault else 0,
                elapsed_us=reset // 10,
                captured_words=min(19999, reset // 8), capture_loss=0, event_overflow=False)
    controller = dict(experiment="rp2040_eeprom_smoke", retry_enabled=case["retry"],
                      trigger_seen=1, trigger_wait_us=1000, case_start_us=30000,
                      program_called=1, program_ret=2, program_begin_us=20,
                      program_end_us=(program_stop + 50) // 10,
                      program_to_read_gap_us=100, attempts=n_attempts,
                      retry_wait_us=retry_wait, release_elapsed_us=(done - 1) // 10,
                      done_elapsed_us=done // 10, case_budget_ok=1,
                      released_levels_sda_bit0_scl_bit1=1 if case_id == "stopped_host" else 3,
                      terminal_phase="read_value_matches" if success else "pointer_write_failed",
                      read_attempts=attempts)
    return dict(samples=data, host=host, controller=controller, events=wave.events,
                program_stop=program_stop, done=done, reset=reset)


def host_bytes(scenario):
    events = scenario["events"]
    return (line(scenario["host"]) +
            b"".join(("event kind=%d cycle=%d value=%d\n" %
                      (e["kind"], e["cycle"], e["value"])).encode() for e in events) +
            ("END eeprom-host-v1 events=%d\n" % len(events)).encode())


def acquire(directory, scenario, case_id):
    """Feed fragmented fake transport into production collector; never open USB."""
    rig = Rig(case=CASES[case_id])
    rig.host_tail = [host_bytes(scenario)]
    rig.controller_tail = [line(scenario["controller"])]
    rig.frame = [make_export(samples=scenario["samples"], prefix=b"")]
    report = collect.collect(directory, PORTS, CASES[case_id], rig.open,
                             case_id=case_id, provenance={"origin": ORIGIN},
                             limits=LIMITS, monotonic=rig.clock.now, sleep=rig.clock.sleep)
    if not report["acquisition_ok"]:
        raise ValueError("Synthetic acquisition rejected: " + str(report.get("error")))
    if rig.writes != ["recorder", "controller", "host"]:
        raise ValueError("Wrong synthetic arming order")
    if rig.queries != list(PORTS):
        raise ValueError("Wrong synthetic startup query order")
    return report


def acquire_probe(directory, mutation=None):
    rig = Rig(probe=True)
    # probe_main.c explicitly leaves data, request, command, reset and trigger
    # outputs enabled but low. GP28 must remain an input for its whole capture.
    host_outputs = ((1 << 11) - 1) | (1 << 20) | (1 << 21)
    fields = dict(cleanup_gpio_oe=host_outputs, cleanup_gpio_levels=0)
    if mutation == "probe_tap_driven":
        fields["cleanup_gpio_oe"] |= 1 << 28
    elif mutation == "probe_command_high":
        fields["cleanup_gpio_levels"] |= 1 << 9
    elif mutation == "probe_command_not_output":
        fields["cleanup_gpio_oe"] &= ~(1 << 9)
    rig.frame = [make_export("host-probe", prefix=b"", fields=fields)]
    report = collect.collect(directory, {"probe": PORTS["host"]}, None, rig.open,
                             mode="probe", provenance={"origin": ORIGIN},
                             limits=LIMITS, monotonic=rig.clock.now, sleep=rig.clock.sleep)
    if not report["acquisition_ok"]:
        raise ValueError("Synthetic calibration rejected: " + str(report.get("error")))
    if rig.queries != ["probe"] or rig.writes != ["probe"]:
        raise ValueError("Probe requires exactly one startup query and arm")
    return report


def mutate_raw(directory, mutation):
    path = directory / "host.raw"
    if mutation == "changed_raw_hash":
        path.write_bytes(path.read_bytes() + b"x")
    elif mutation == "missing_host_end":
        raw = path.read_bytes()
        path.write_bytes(raw[:raw.rindex(b"END eeprom-host-v1")])
        # Deliberately update the recorded hash so this tests independent END
        # validation, not merely whether a saved stream changed its hash.
        report_path = directory / "report.json"
        report = json.loads(report_path.read_text())
        report["streams"]["host"].update(bytes=path.stat().st_size, sha256=digest(path))
        report_path.write_text(json.dumps(report, indent=2) + "\n")


def run(output):
    output.mkdir(parents=True, exist_ok=False)
    paths = [Path(__file__).resolve(), HERE / "evaluate_trial.py", HERE / "measurement_test.py",
             HERE / "measurement_decode.py", HERE / "collect.py", HERE / "test_collect.py",
             HERE / "cases.json"]
    sources = {str(p.relative_to(ROOT)): digest(p) for p in paths}
    probe_dir = output / "probe"
    acquire_probe(probe_dir)
    scenarios = [(case, case, None) for case in CASES]
    scenarios += [(mutation, case, mutation) for mutation, case in [
        ("wrong_reply_byte", "paired_instant"), ("wrong_ack", "paired_busy"),
        ("clock_ratio", "paired_busy"), ("missing_done", "paired_instant"),
        ("premature_reset", "paired_busy"), ("late_ack", "paired_busy"),
        ("late_freshness", "paired_busy"), ("retry_too_early", "paired_busy"),
        ("changed_raw_hash", "paired_instant"), ("missing_host_end", "paired_instant"),
        ("duplicate_event", "paired_instant"), ("grant_value_mismatch", "paired_instant"),
        ("grant_after_launch", "paired_instant"),
        ("fault_controller_claims_read", "stopped_host"),
        ("fault_wrong_pending_address", "stale_choice"),
        ("probe_tap_driven", "paired_instant"),
        ("probe_command_high", "paired_instant"),
        ("probe_command_not_output", "paired_instant"),
    ]]
    results = []
    for name, case_id, mutation in scenarios:
        directory = output / name
        row = dict(id=name, case_id=case_id, mutation=mutation, origin=ORIGIN,
                   expected="rejected" if mutation else "passed_trace_checks", status="fail")
        try:
            scenario = build_scenario(case_id, mutation)
            acquire(directory, scenario, case_id)
            mutate_raw(directory, mutation)
            case_probe = probe_dir
            if mutation and mutation.startswith("probe_"):
                case_probe = output / (name + "-probe")
                acquire_probe(case_probe, mutation)
            evaluation = evaluate_trial.evaluate(directory, case_probe)
            path = directory / "evaluation.json"
            path.write_text(json.dumps(evaluation, indent=2, sort_keys=True) + "\n")
            row.update(actual=evaluation["status"], rejection=evaluation.get("error"),
                       evaluation_sha256=digest(path))
            if evaluation["status"] != row["expected"]:
                raise ValueError("Unexpected evaluator result: " + str(evaluation.get("error", evaluation["status"])))
            if evaluation["physical_success_claimed"] is not False or (
                    evaluation["status"] == "passed_trace_checks" and evaluation["origin"] != ORIGIN):
                raise ValueError("Synthetic origin or no-physical-claim boundary lost")
            row["status"] = "pass"
        except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
            row["failure"] = str(exc)
        results.append(row)
        print(name + ": " + row["status"] + (": " + row.get("failure", "") if row["status"] == "fail" else ""), flush=True)
    unchanged = all(digest(ROOT / name) == value for name, value in sources.items())
    passed = unchanged and all(r["status"] == "pass" for r in results)
    report = dict(schema="eeprom-evaluator-synthetic-tests-v1", status="pass" if passed else "fail",
                  source_sha256=sources, sources_unchanged=unchanged, cases=results,
                  positive_count=len(CASES), negative_count=len(scenarios) - len(CASES),
                  physical_success_claimed=False,
                  scope="Constructed digital waveforms and fake fragmented USB transport; no physical, CPU or RTL execution evidence.")
    (output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Fresh output directory required; nothing overwritten")
    report = run(args.output.resolve())
    print(report["status"], args.output / "report.json")
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
