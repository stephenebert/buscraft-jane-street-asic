"""Portable pin-evidence fixtures and false-pass controls for candidate helpers.

The fixture emits open-drain SCL/SDA edges directly, without a device model,
native compiler, simulator, network, or previous build directory. It deliberately
uses different bus timing and valid retry schedules from the integration bench.
"""

from copy import deepcopy
import unittest

from tools.at24_candidate_contract import assess_case
from tools.audit_eeprom_breakpoint_traces import Decoded


class PinFixture:
    def __init__(self, case_id):
        self.case_id = case_id
        self.chosen = "instant" if case_id == "instant_ready" else "busy"
        self.selected = None
        self.clock = 0
        self.drive, self.enable, self.pending = 3, 0, False
        self.transitions, self.history, self.responses, self.ipc = [], [], [], []
        self.write_stop = None
        self.reads = self.sleeps = self.requests = 0
        self.last_read = self.byte = None
        self.emit(advance=0)

    def emit(self, drive=None, enable=None, pending=None, advance=8):
        self.clock += advance
        if drive is not None:
            self.drive = drive
        if enable is not None:
            self.enable = enable
        if pending is not None:
            self.pending = pending
        self.transitions.append(dict(cycle=self.clock, stage="controller",
            resolved=self.drive & (~self.enable & 3), target_output=0,
            target_enable=self.enable, controller_drive=self.drive,
            awaiting_authorization=self.pending))

    def observed(self, kind, value=None):
        self.history.append(dict(index=len(self.history), kind=kind, value=value,
            cycle=self.clock, source="public_rx" if kind in ("byte", "master_ack")
            else "frontend_and_observed_" + kind))

    def start(self):
        self.emit(3)
        self.emit(2)
        self.observed("start")
        self.emit(0)

    def stop(self):
        self.emit(0)
        self.emit(2)
        self.emit(3)
        self.observed("stop")

    def candidates(self, kind, value, address=False):
        if self.selected:
            return [[self.selected, value]]
        if kind == "ack" and address and self.write_stop is not None:
            busy = self.case_id == "permanently_busy" or self.clock < self.write_stop + 40000
            values = [["instant", 0], ["busy", int(busy)]]
        else:
            values = [["instant", value], ["busy", value]]
        if values[0][1] != values[1][1]:
            self.selected = self.chosen
        return values

    def proposal(self, kind, value, address=False):
        candidates = self.candidates(kind, value, address)
        identity = len(self.responses) * 2 + 1
        proposal = dict(identifier=identity, kind=kind, cycle=self.clock, candidates=candidates)
        row = dict(cycle=self.clock, proposal=proposal,
                   divergent=len({p[1] for p in candidates}) > 1,
                   selected=self.selected, authorized_cycle=self.clock,
                   grant=dict(proposal_id=identity, kind=kind, value=value, cycle=self.clock))
        self.responses.append(row)
        return row

    def send(self, value, ack=0, address=False):
        for bit in range(7, -1, -1):
            sda = (value >> bit) & 1
            self.emit(sda)
            self.emit(sda | 2)
            self.emit(sda)
        self.emit(1, 2, True)
        self.observed("byte", value)
        row = self.proposal("ack", ack, address)
        self.emit(enable=3 if ack == 0 else 2, pending=False)
        row["launch_cycle"] = self.clock
        self.emit(enable=1 if ack == 0 else 0)
        self.emit(3)
        self.emit(1)
        self.emit(enable=0)

    def receive(self, value=0xCA):
        self.emit(1, 2, True)
        row = self.proposal("read", value)
        self.emit(pending=False)
        row["launch_cycle"] = self.clock
        for bit in range(7, -1, -1):
            enable = 0 if value & (1 << bit) else 1
            self.emit(1, enable | 2)
            self.emit(enable=enable)
            self.emit(3)
            self.emit(1)
        self.emit(1, 0)
        self.emit(3)
        self.emit(1)
        self.observed("master_ack", 1)

    def request(self, payload):
        self.requests += 1
        self.ipc.append(dict(cycle=self.clock, direction="request", payload=payload))

    def reply(self, text):
        self.ipc.append(dict(cycle=self.clock, direction="reply", payload=text))

    def write(self):
        self.request(dict(op="write", addr=0x50, tx=[3, 0xCA]))
        self.start()
        self.send(0xA0, address=True)
        self.send(3)
        self.send(0xCA)
        self.stop()
        self.write_stop = self.clock
        self.reply("IO 0 %d 0" % (self.clock // 20000))

    def read(self):
        self.reads += 1
        self.request(dict(op="write_read", addr=0x50, tx=[3], read_len=1))
        ack = int(self.chosen == "busy" and (self.case_id == "permanently_busy"
                  or self.clock < self.write_stop + 40000))
        self.start()
        self.send(0xA0, ack, address=True)
        if not ack:
            self.send(3)
            self.start()
            self.send(0xA1, address=True)
            self.receive()
        self.stop()
        self.last_read, self.byte = (-5, 0x35) if ack else (0, 0xCA)
        self.reply("IO %d %d %d" % (self.last_read, self.clock // 20000, 0 if ack else 0xCA))

    def sleep(self):
        self.sleeps += 1
        self.request(dict(op="sleep", request_ms=1))
        clocks = 20000 if self.case_id == "normal_wakeup" else 100000
        self.emit(advance=clocks)
        self.ipc.append(dict(cycle=self.clock, direction="scheduler", requested_ms=1,
                             actual_clocks=clocks))
        self.reply("SLEEP %d" % (self.clock // 20000))

    def finish(self):
        final = dict(op="final", variant="synthetic_candidate", write_ret=1,
            read_called=True, read_ret=self.last_read, read_byte=self.byte,
            write_attempts=1, read_attempts=self.reads, sleep_calls=self.sleeps,
            requests=self.requests, virtual_ms=self.clock // 20000)
        self.ipc.append(dict(cycle=self.clock, direction="request", payload=deepcopy(final)))
        decoded = Decoded(self.transitions)
        trace = dict(transitions=self.transitions, wire_events=deepcopy(decoded.events),
            wire_violations=deepcopy(decoded.violations), model_history=self.history,
            responses=self.responses, driver_ipc=self.ipc, driver_final=final,
            failure=None, helper_returncode=0, helper_stderr="")
        runtime = dict(begin_cycle=0, elapsed_clocks=self.clock,
                       end_status=dict(fault=False, error=False), released=True)
        return dict(id=self.case_id), trace, runtime


def fixture(case_id, wait_before_read=False, skip_retry=False):
    wire = PinFixture(case_id)
    wire.write()
    if wait_before_read:
        wire.sleep()
        if case_id == "normal_wakeup":
            wire.sleep()
    wire.read()
    if wire.last_read != 0 and case_id != "permanently_busy":
        wire.sleep()
        if not skip_retry:
            wire.read()
            if wire.last_read != 0:
                wire.sleep()
                wire.read()
    return wire.finish()


class CandidateContractTests(unittest.TestCase):
    def assert_passes(self, case):
        result = assess_case(*case)
        self.assertTrue(result["passed"], result["failures"])
        self.assertEqual(result["verdict"], "passed")
        return result

    def assert_fails(self, case, code=None):
        result = assess_case(*case)
        self.assertFalse(result["passed"])
        if code:
            self.assertIn(code, [r["code"] for r in result["failures"]], result)
        return result

    def test_all_four_case_outcomes_from_independent_pin_fixture(self):
        for case_id in ("instant_ready", "normal_wakeup", "delayed_wakeup", "permanently_busy"):
            with self.subTest(case_id=case_id):
                self.assert_passes(fixture(case_id))

    def test_legitimate_wait_before_read_needs_no_disagreement_or_fixed_attempt_count(self):
        result = self.assert_passes(fixture("normal_wakeup", wait_before_read=True))
        self.assertEqual(result["observed"]["read_attempts"], 1)
        self.assertIsNone(result["first_disagreement"])

    def test_delayed_wakeup_missing_retry_is_behavioral_failure(self):
        result = self.assert_fails(fixture("delayed_wakeup", skip_retry=True), "candidate_behavior")
        self.assertEqual(result["verdict"], "behavioral_failure")
        self.assertIn("did not retry", result["failures"][0]["message"])

    def test_false_success_on_permanently_busy_device_is_rejected(self):
        case = fixture("permanently_busy")
        case[1]["driver_final"]["read_ret"] = 0
        case[1]["driver_ipc"][-1]["payload"]["read_ret"] = 0
        self.assert_fails(case, "candidate_behavior")

    def test_final_data_cannot_be_invented_by_candidate(self):
        case = fixture("instant_ready")
        for final in (case[1]["driver_final"], case[1]["driver_ipc"][-1]["payload"]):
            final["read_byte"] = 0xAB
        self.assert_fails(case, "candidate_behavior")

    def test_forged_native_io_reply_cannot_override_actual_nack(self):
        case = fixture("permanently_busy")
        reply = next(r for r in reversed(case[1]["driver_ipc"]) if r["direction"] == "reply")
        reply["payload"] = reply["payload"].replace("IO -5", "IO 0")
        self.assert_fails(case, "native_wire_consistency")

    def test_silent_missing_sleep_or_invented_count_is_rejected(self):
        case = fixture("delayed_wakeup")
        case[1]["driver_ipc"] = [r for r in case[1]["driver_ipc"] if r["direction"] != "scheduler"]
        self.assert_fails(case, "native_wire_consistency")
        case = fixture("instant_ready")
        for final in (case[1]["driver_final"], case[1]["driver_ipc"][-1]["payload"]):
            final["read_attempts"] = 7
        self.assert_fails(case, "candidate_behavior")

    def test_wrong_condition_cannot_relabel_instant_wire_success(self):
        case = fixture("instant_ready")
        case[0]["id"] = "permanently_busy"
        self.assert_fails(case, "device_timing")

    def test_grant_and_wire_cannot_disagree(self):
        case = fixture("permanently_busy")
        case[1]["responses"][-1]["grant"]["value"] = 0
        self.assert_fails(case, "response_evidence")

    def test_model_cannot_consume_an_invented_byte(self):
        case = fixture("instant_ready")
        next(r for r in case[1]["model_history"] if r["kind"] == "byte")["value"] = 0xA2
        self.assert_fails(case, "model_input_provenance")

    def test_corrupt_pin_resolution_is_detected_independently(self):
        case = fixture("instant_ready")
        case[1]["transitions"][0]["resolved"] = 0
        self.assert_fails(case, "decode")

    def test_execution_error_preserves_evidence_and_is_not_a_behavioral_pass(self):
        case = fixture("instant_ready")
        case[1]["failure"] = "native timeout"
        before = deepcopy(case)
        result = self.assert_fails(case, "execution")
        self.assertEqual(result["verdict"], "execution_or_evidence_failure")
        self.assertIsNotNone(result["independently_decoded_wire"])
        self.assertEqual(case, before)

    def test_malformed_and_incomplete_evidence_fails_closed(self):
        for value in (None, [], {}, {"id": []}, {"id": "unknown"}):
            with self.subTest(spec=value):
                self.assertFalse(assess_case(value, {}, {})["passed"])
        for field, value in (("transitions", None), ("driver_ipc", []),
                             ("responses", None), ("model_history", None)):
            case = fixture("instant_ready")
            case[1][field] = value
            with self.subTest(field=field):
                self.assert_fails(case)

    def test_core_bound_and_boolean_status_are_not_coerced(self):
        for key, value in (("elapsed_clocks", 262144), ("elapsed_clocks", True),
                           ("released", False), ("end_status", {"fault": 0, "error": False})):
            case = fixture("instant_ready")
            case[2][key] = value
            self.assert_fails(case, "input_contract")


if __name__ == "__main__":
    unittest.main()
