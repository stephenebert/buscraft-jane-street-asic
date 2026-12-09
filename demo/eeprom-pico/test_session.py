#!/usr/bin/env python3
"""Compile C11 session code and compare every operation with the frozen Python model.

Writes a fresh local evidence directory, including compiler output, all native
request/reply snapshots and a JSON result. This does not execute MCU firmware,
access GPIO, simulate RTL, or change the Python model's launch guard.
"""

import argparse
import dataclasses
import hashlib
import io
import json
from pathlib import Path
import select
import shutil
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from experiments.eeprom_breakpoint import EepromSession, SessionError, StaleProposalError


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def plain(value):
    if dataclasses.is_dataclass(value):
        value = dataclasses.asdict(value)
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(item) for item in value]
    return value


def proposal(value):
    if value is None:
        return None
    return dict(plain(value), divergent=value.divergent)


def reference_state(s):
    first = s.first_internal_divergence
    event = s.history[-1] if s.history else None
    return dict(cycle=s._cycle, revision=s._revision, serial=s._serial,
                event_count=len(s.history), selected=s.selected, retired=plain(s.retired),
                aborted=s.aborted, abort_reason=int(s.abort_reason) if s.abort_reason else None,
                last_event=None if event is None else dict(kind=event.kind, value=event.value, cycle=event.cycle),
                models=plain(s.states()), proposal=proposal(s._proposal), grant=plain(s._grant),
                first_reply=proposal(s.first_reply_divergence),
                first_internal=None if first is None else dict(event_index=first[0], models=plain(first[1])))


class Differential:
    def __init__(self, test, mask=3, forever=False, initial=0x35):
        self.test = test
        test.serial += 1
        self.path = test.output / "traces" / (test.id().split(".")[-1] + "-" + str(test.serial) + ".jsonl")
        self.log = self.path.open("x")
        self.native = subprocess.Popen([str(test.binary)], stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.ref = None
        self.proposals, self.grants = {}, {}
        self.now = 0
        self.closed = False
        test.addCleanup(self.close)
        self.call("INIT", mask, int(forever), initial)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.native.stdin.close()
        try:
            code = self.native.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.native.kill()
            self.native.wait()
            raise AssertionError("Native session test bridge did not exit")
        finally:
            self.log.close()
        diagnostic = self.native.stderr.read()
        self.native.stdout.close()
        self.native.stderr.close()
        self.test.assertEqual(code, 0, diagnostic)

    def call(self, op, *args, error=0, exception=SessionError):
        command = op + "".join(" " + str(arg) for arg in args)
        self.native.stdin.write(command + "\n")
        self.native.stdin.flush()
        if not select.select([self.native.stdout], [], [], 5)[0]:
            raise AssertionError("Native session response timed out: " + command)
        line = self.native.stdout.readline()
        self.test.assertTrue(line, "Native bridge exited: " + command)
        observed = json.loads(line)
        caught = None
        try:
            if op == "INIT":
                names = tuple(name for bit, name in ((1, "instant"), (2, "busy")) if args[0] & bit)
                self.ref = EepromSession(names, busy_forever=bool(args[1]), initial=args[2])
            elif op == "START": self.ref.observe_start(args[0])
            elif op == "BYTE": self.ref.observe_byte(args[0], args[1])
            elif op == "MASTER": self.ref.observe_master_ack(args[0], args[1])
            elif op == "STOP": self.ref.observe_stop(args[0])
            elif op == "PREP":
                value = (self.ref.prepare_ack if args[0] == 1 else self.ref.prepare_read)(args[1])
                self.proposals[value.identifier] = value
            elif op == "AUTH":
                value = self.ref.authorize(self.proposals.get(args[0]),
                                          {0: None, 1: "instant", 2: "busy"}.get(args[1], "invalid"), args[2])
                self.grants[value.identifier] = value
            elif op == "LAUNCH":
                self.test.assertEqual(args[2], 256, "Differential cases preserve the Python guard")
                self.ref.mark_launched(self.grants.get(args[0]), args[1])
            elif op == "ADV": self.ref.advance(args[0])
            elif op == "ABORT": self.ref.abort(str(args[0]) if args[0] else "", args[1])
            elif op != "SNAP": raise AssertionError("Unknown test operation")
        except ValueError as exc:
            caught = exc
        expected = reference_state(self.ref)
        self.log.write(json.dumps(dict(command=command, native=observed, reference=expected,
                                       reference_error=None if caught is None else
                                       dict(type=type(caught).__name__, message=str(caught)))) + "\n")
        self.log.flush()
        self.test.operations += 1
        self.test.assertEqual(observed["result"], error, command + ": " + observed["error"])
        if error:
            self.test.assertIs(type(caught), exception, command + ": " + repr(caught))
        else:
            self.test.assertIsNone(caught, command + ": " + repr(caught))
        self.test.assertEqual(observed["state"], expected, command)
        self.state = observed["state"]
        return self.state

    def at(self, now=None):
        self.now = self.now + 10 if now is None else now
        return self.now

    def start(self, now=None): self.call("START", self.at(now))
    def stop(self, now=None): self.call("STOP", self.at(now)); return self.now
    def byte(self, value, now=None): self.call("BYTE", value, self.at(now))
    def prep(self, kind=1, now=None):
        return self.call("PREP", kind, self.at(now))["proposal"]["identifier"]
    def auth(self, pid, choice=0, now=None):
        return self.call("AUTH", pid, choice, self.at(now))["grant"]["identifier"]
    def launch(self, gid, now=None): self.call("LAUNCH", gid, self.at(now), 256)
    def reply(self, kind=1, choice=0):
        p = self.prep(kind)
        g = self.auth(p, choice)
        value = self.state["grant"]["value"]
        self.launch(g)
        return value
    def ack(self, byte, choice=0): self.byte(byte); return self.reply(choice=choice)
    def write(self, address=3, value=0xCA):
        self.start()
        self.test.assertEqual(self.ack(0xA0), 0)
        self.test.assertEqual(self.ack(address), 0)
        self.test.assertEqual(self.ack(value), 0)
        return self.stop()
    def read(self, address=3):
        self.start()
        self.test.assertEqual(self.ack(0xA0), 0)
        self.test.assertEqual(self.ack(address), 0)
        self.start()
        self.test.assertEqual(self.ack(0xA1), 0)
        value = self.reply(2)
        self.call("MASTER", 1, self.at())
        self.stop()
        return value


class SessionTests(unittest.TestCase):
    output = binary = None
    total_operations = 0

    def setUp(self):
        self.serial = self.operations = 0

    def tearDown(self):
        type(self).total_operations += self.operations

    def session(self, **kwargs): return Differential(self, **kwargs)

    def test_matched_and_mismatched_address_replies(self):
        d = self.session()
        for address, expected in ((0xA2, 1), (0xA3, 1), (0xA0, 0), (0xA1, 0)):
            d.start()
            self.assertEqual(d.ack(address), expected)
            d.stop()
        self.assertIsNone(d.state["selected"])
        self.assertIsNone(d.state["first_reply"])

    def test_selected_instant_and_busy_continue_and_retired_freezes(self):
        for choice in (1, 2):
            d = self.session()
            stop = d.write()
            self.assertIsNotNone(d.state["first_internal"])
            self.assertIsNone(d.state["first_reply"])
            d.start()
            self.assertEqual(d.ack(0xA0, choice), choice - 1)
            self.assertEqual(d.state["selected"], ("instant", "busy")[choice - 1])
            retired = dict(d.state["models"])[d.state["retired"][0]]
            d.stop()
            d.call("ADV", stop + 50000)
            d.now = stop + 50000
            self.assertEqual(dict(d.state["models"])[d.state["retired"][0]], retired)
            self.assertEqual(d.read(), 0xCA)
            self.assertEqual(dict(d.state["models"])[d.state["retired"][0]], retired)

    def test_fixed_modes_and_read_pointer_wrap(self):
        for mask in (1, 2):
            d = self.session(mask=mask)
            stop = d.write(15, 0xE7)
            d.call("ADV", stop + 40000)
            d.now = stop + 40000
            d.start()
            self.assertEqual(d.ack(0xA1), 0)
            self.assertEqual(d.reply(2), 0xE7)
            d.call("MASTER", 0, d.at())
            self.assertEqual(d.reply(2), 0x35)
            d.call("MASTER", 1, d.at())
            d.stop()
            self.assertIsNone(d.state["selected"])
            self.assertEqual(d.state["retired"], [])

    def test_forever_busy_has_no_finite_expiry(self):
        d = self.session(forever=True)
        d.write()
        d.start()
        self.assertEqual(d.ack(0xA0, 2), 1)
        d.stop()
        d.call("ADV", 10**12)
        d.now = 10**12
        d.start()
        self.assertEqual(d.ack(0xA1), 1)
        self.assertTrue(dict(d.state["models"])["busy"]["programming"])
        self.assertIsNone(dict(d.state["models"])["busy"]["busy_until"])

    def test_authorization_before_and_at_programming_completion(self):
        for offset in (-1, 0):
            d = self.session()
            deadline = d.write() + 40000
            d.start()
            d.byte(0xA0)
            pid = d.prep()
            if offset < 0:
                d.auth(pid, 2, deadline + offset)
                self.assertEqual(d.state["grant"]["expires_at"], deadline)
            else:
                d.call("AUTH", pid, 2, deadline, error=8, exception=StaleProposalError)
                self.assertIsNone(d.state["selected"])
                self.assertEqual(dict(d.state["models"])["busy"]["memory"][3], 0xCA)
            d.call("ABORT", 1, deadline + 1)

    def test_launch_guard_boundary_and_timer_staleness(self):
        for distance, error in ((257, 0), (256, 11), (1, 11), (0, 8)):
            d = self.session()
            deadline = d.write() + 40000
            d.start()
            d.byte(0xA0)
            gid = d.auth(d.prep(), 2)
            d.call("LAUNCH", gid, deadline - distance, 256, error=error, exception=StaleProposalError)
            if error:
                self.assertIsNotNone(d.state["grant"])
                d.call("ABORT", 2, deadline + 1)

    def test_time_advances_during_an_agreed_reply_hold(self):
        d = self.session()
        deadline = d.write() + 40000
        d.start()
        d.byte(0xA2)  # Both models NACK a foreign address, independent of readiness.
        pid = d.prep()
        self.assertFalse(d.state["proposal"]["divergent"])
        gid = d.auth(pid, now=deadline)
        self.assertIsNone(d.state["grant"]["expires_at"])
        d.launch(gid, deadline + 1)
        self.assertEqual(dict(d.state["models"])["busy"]["memory"][3], 0xCA)
        self.assertIsNone(d.state["selected"])

    def test_replaced_and_consumed_tokens_cannot_launch(self):
        d = self.session()
        d.start()
        d.byte(0xA0)
        old = d.prep()
        current = d.prep()
        d.call("AUTH", old, 0, d.at(), error=7, exception=StaleProposalError)
        d.call("AUTH", current + 99, 0, d.at(), error=7, exception=StaleProposalError)
        gid = d.auth(current)
        d.call("PREP", 1, d.at(), error=3)
        d.call("START", d.at(), error=3)
        d.call("LAUNCH", gid + 99, d.at(), 256, error=10, exception=StaleProposalError)
        d.launch(gid)
        d.call("LAUNCH", gid, d.at(), 256, error=10, exception=StaleProposalError)

    def test_observation_order_and_unsupported_phase_fail_closed(self):
        d = self.session()
        d.start(20)
        d.call("BYTE", 0xA0, 19, error=4)
        d.call("PREP", 2, 21, error=5)
        d.call("BYTE", 256, 22, error=1, exception=ValueError)
        d.call("MASTER", 2, 22, error=1, exception=ValueError)
        for op, args in (("START", ()), ("STOP", ()), ("BYTE", (3,))):
            d = self.session()
            d.start()
            d.byte(0xA0)
            d.prep()
            d.call(op, *args, d.at(), error=5)
            d.call("ABORT", 3, d.at())
        d = self.session()
        d.call("MASTER", 0, 5, error=5)

    def test_invalid_model_selection_and_word_address(self):
        for mask, wrong in ((3, 1), (1, 2), (2, 1)):
            d = self.session(mask=mask)
            d.start()
            d.byte(0xA0)
            pid = d.prep()
            d.call("AUTH", pid, wrong, d.at(), error=9)
            d.launch(d.auth(pid))
            d.byte(16)
            gid = d.auth(d.prep())
            d.call("LAUNCH", gid, d.at(), 256, error=6)
        d = self.session()
        d.write()
        d.start()
        d.byte(0xA0)
        pid = d.prep()
        d.call("AUTH", pid, 0, d.at(), error=9)
        d.launch(d.auth(pid, 1))
        d.byte(3)
        pid = d.prep()
        d.call("AUTH", pid, 2, d.at(), error=9)

    def test_abort_invalidates_tokens_and_blocks_responses(self):
        d = self.session()
        d.start()
        d.byte(0xA0)
        pid = d.prep()
        gid = d.auth(pid)
        d.call("ABORT", 0, d.at(), error=1, exception=ValueError)
        d.call("ABORT", 4, d.at())
        d.call("START", d.at(), error=2)
        d.call("PREP", 1, d.at(), error=2)
        d.call("AUTH", pid, 0, d.at(), error=7, exception=StaleProposalError)
        d.call("LAUNCH", gid, d.at(), 256, error=10, exception=StaleProposalError)
        d.call("ABORT", 4, d.at(), error=2)
        d.call("ADV", d.at())

    def test_backdated_clock_queries_do_not_reverse_device_time(self):
        d = self.session()
        stop = d.write()
        d.call("ADV", stop + 40000)
        d.call("ADV", stop)
        d.start(stop + 1)  # Ordered wire observation can trail advanced host time.
        self.assertEqual(d.ack(0xA1), 0)
        self.assertEqual(d.reply(2), 0xCA)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/eeprom-pico-session-01")
    parser.add_argument("--cc", default=shutil.which("cc"))
    args = parser.parse_args()
    output = args.output.resolve()
    if ROOT / "build" not in output.parents:
        parser.error("Use a fresh output directory under the repository build/")
    output.mkdir(parents=True, exist_ok=False)
    (output / "traces").mkdir()
    files = [HERE / name for name in ("eeprom_session.h", "eeprom_session.c", "session_test_bridge.c", "test_session.py")]
    files += [ROOT / "experiments/eeprom_breakpoint.py", ROOT / "tools/protocol_program.py", ROOT / "tools/uart_program.py"]
    before = {str(path.relative_to(ROOT)): sha(path) for path in files}
    binary = output / "session-test"
    compiler = Path(args.cc).resolve()
    command = [str(compiler), "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-I", str(HERE),
               str(HERE / "eeprom_session.c"), str(HERE / "session_test_bridge.c"), "-o", str(binary)]
    compiled = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30)
    (output / "compile.log").write_text(compiled.stdout)
    report = dict(schema="eeprom-portable-c-session-v1", status="failed", source_sha256=before,
                  compile_command=command, compile_returncode=compiled.returncode,
                  compiler_sha256=sha(compiler),
                  compiler_version=subprocess.check_output([str(compiler), "--version"], text=True).strip(),
                  scope="Native C session vs unchanged Python reference; no MCU, GPIO, RTL or physical timing validation.")
    if compiled.returncode == 0:
        SessionTests.output, SessionTests.binary = output, binary
        stream = io.StringIO()
        result = unittest.TextTestRunner(stream=stream, verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(SessionTests))
        (output / "tests.log").write_text(stream.getvalue())
        print(stream.getvalue(), end="")
        report.update(tests=result.testsRun, failures=len(result.failures), errors=len(result.errors),
                      skips=len(result.skipped),
                      operations=SessionTests.total_operations,
                      status="passed" if result.wasSuccessful() else "failed")
    else:
        print(compiled.stdout)
    after = {str(path.relative_to(ROOT)): sha(path) for path in files}
    report["sources_unchanged"] = before == after
    if before != after:
        report["status"] = "failed"
    report["artifacts"] = {str(path.relative_to(output)): sha(path) for path in output.rglob("*") if path.is_file()}
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: report.get(key) for key in ("status", "tests", "operations", "sources_unchanged")}))
    print("Report:", output / "report.json")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
