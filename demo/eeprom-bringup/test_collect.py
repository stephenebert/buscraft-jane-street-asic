#!/usr/bin/env python3
"""Fake-stream and owned OS pseudo-terminal tests; never open USB devices.

The injected test decoder checks independent framing/CRC but does not claim
waveform validity. Separate tests use the real measurement decoder when present.
"""
import hashlib
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zlib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect as c

CASES = json.loads((HERE / "cases.json").read_text())["cases"]
PORTS = {role: "/dev/cu.fake-eeprom-" + role for role in ("host", "controller", "recorder")}
LIMITS = c.Limits(preflight_s=2, arm_s=2, trial_s=5, quiet_s=.02,
                  drain_s=.1, total_s=12, poll_s=.001)
TEST_OUTPUT = None


def line(value):
    return json.dumps(value, separators=(",", ":")).encode() + b"\n"


def measurement(profile="recorder8", **changes):
    p = c.PROFILES[profile]
    # Intentionally contains newline, CR, braces and apparent END text inside
    # binary payload. Transport must honor byte length instead of line parsing.
    seed = bytes(range(256)) + b'\nEND eeprom-measurement-v1\n{"format":"x"}\r\n'
    payload = (seed * (p["payload_bytes"] // len(seed) + 1))[:p["payload_bytes"]]
    header = dict(format=c.FORMAT, profile=profile, status="complete", complete=True,
                  bytes=len(payload), crc32="%08x" % zlib.crc32(payload), loss_flags=0,
                  overflow=False, **{k: v for k, v in p.items() if k != "payload_bytes"})
    header.update(changes)
    return line(header) + payload + b"\nEND eeprom-measurement-v1\n"


def fixture_decoder(path):
    raw = path.read_bytes()
    try:
        start = raw.index(b'{"format":')
        end = raw.index(b"\n", start)
        header = json.loads(raw[start:end])
        count = header["bytes"]
        payload = raw[end + 1:end + 1 + count]
        assert len(payload) == count
        assert raw[end + 1 + count:] == b"\nEND eeprom-measurement-v1\n"
        assert "%08x" % zlib.crc32(payload) == header["crc32"]
        assert header["loss_flags"] == 0 and not header["overflow"]
        assert header["complete"] and header["status"] == "complete"
        return dict(status="accepted", synthetic_transport_fixture=True,
                    input_sha256=hashlib.sha256(raw).hexdigest())
    except (AssertionError, KeyError, ValueError):
        return dict(status="rejected", synthetic_transport_fixture=True)


def idle_measurement(profile):
    """Valid empty acquisition, deliberately insufficient for physical acceptance."""
    probe = profile == "host-probe"
    payload = bytes(4000) if probe else bytes([7]) * 160000
    header = dict(format=c.FORMAT, profile=profile, status="complete", complete=True,
                  words=1000 if probe else 40000, samples=32000 if probe else 160000,
                  bytes=len(payload), crc32="%08x" % zlib.crc32(payload), loss_flags=0,
                  overflow=False, sys_hz=120000000, pio_divider=3 if probe else 6,
                  instructions_per_sample=2, sample_hz=20000000 if probe else 10000000,
                  sample_bits=1 if probe else 8, sample_base_gpio=28 if probe else 0,
                  trigger_gpio=20 if probe else 2, packing="u32le-lsb-first", clock_measured=False,
                  trigger_edge_recorded=False, input_sync_stages=2,
                  nominal_duration_us=1600 if probe else 16000, cleanup_gpio_levels=0, cleanup_gpio_oe=0,
                  probe_ratio=dict(period_count=0, period_sum_samples=0, min_period_samples=0,
                                   max_period_samples=0, nominal_hz_numerator=0, nominal_hz_denominator=0))
    return line(header) + payload + b"\nEND eeprom-measurement-v1\n"


def banner(role, case):
    if role == "host":
        return ("EEPROM_HOST_PREPARATION policy=%d mask=%d decision_us=%d guard_cycles=4000 "
                "sample_hz=20000000 physical_timing_verified=0 stall_us=%d profile=bringup-v1\n"
                "Arm controller and recorder first; then send a to this host. Reset is low.\n" %
                (case["policy"], case["mask"], case["decision_us"], case.get("stall_us", 0))).encode()
    if role == "controller":
        return ("EEPROM_CONTROLLER_SMOKE retry=%d clk_sys=120000000 bus_hz=100000 addr=0x50 "
                "offset=0x03 value=0xca trigger=GP2 done=GP3 sda=GP4 scl=GP5 trigger_window_us=30000000 "
                "io_budget_us=9000 case_budget_us=10000 inter_transfer_gap_us=100 retry_delay_us=5000\n"
                "ARM: send literal a\n" % case["retry"]).encode()
    profile = "host-probe" if role == "probe" else "recorder8"
    p = c.PROFILES[profile]
    return ("EEPROM_MEASUREMENT_PREPARATION profile=%s sample_hz=%d sample_bits=%d "
            "sample_base_gpio=%d trigger_gpio=%d words=%d\n" %
            (profile, p["sample_hz"], p["sample_bits"], p["sample_base_gpio"], p["trigger_gpio"], p["words"])).encode()


def host_result(case):
    error = case["expected_host_error"]
    result = dict(role="host", transport_ok=error == "ok", error=error,
                  model_error=case.get("expected_model_error", "ok"), commands=70, transfers=2,
                  nacks=0, decisions=1, read_valid=error == "ok", read_byte=202, selected=case["policy"],
                  elapsed_us=1500, captured_words=1900, capture_loss=0, event_overflow=False)
    return line(result) + b"event kind=1 cycle=90 value=0\nevent kind=2 cycle=900 value=0\nEND eeprom-host-v1 events=2\n"


def controller_result(case):
    attempt = dict(pointer_called=1, pointer_ret=1, pointer_begin_us=120, pointer_end_us=300,
                   read_called=1, read_ret=1, read_begin_us=302, read_end_us=500, byte=202, read_stop_seen=1)
    return line(dict(experiment="rp2040_eeprom_smoke", retry_enabled=case["retry"], trigger_seen=1,
                     trigger_wait_us=1000, case_start_us=30000, program_called=1, program_ret=2,
                     program_begin_us=1, program_end_us=100, program_to_read_gap_us=100, attempts=1,
                     retry_wait_us=0, release_elapsed_us=510, done_elapsed_us=511, case_budget_ok=1,
                     released_levels_sda_bit0_scl_bit1=3, terminal_phase="read_value_matches",
                     read_attempts=[attempt, attempt]))


class Clock:
    def __init__(self):
        self.value = 0.0

    def now(self):
        return self.value

    def sleep(self, value):
        self.value += value


class Stream:
    def __init__(self, owner, role, initial):
        self.owner, self.role = owner, role
        self.preflight = [initial]
        self.queue = []
        self.received = bytearray()
        self.closed = False
        self.index = 0

    def read(self, n):
        if not self.queue:
            return b""
        item = self.queue[0]
        if isinstance(item, Exception):
            self.queue.pop(0)
            raise item
        if item is None:
            self.queue.pop(0)
            return None
        if item == b"":
            self.queue.pop(0)
            return b""
        # Fragment across headers, payload newlines and trailer boundaries.
        limit = min(n, (1, 2, 5, 31, 1024, 4096)[self.index % 6])
        self.index += 1
        result = item[:limit]
        self.queue[0] = item[limit:]
        if not self.queue[0]:
            self.queue.pop(0)
        self.received.extend(result)
        return result

    def write(self, data):
        if data == b"?":
            assert set(self.owner.opened) == set(self.owner.roles), "Query preceded opening every port"
            assert not self.owner.writes, "Query followed arm"
            assert self.role not in self.owner.queries, "Query repeated"
            self.owner.queries.append(self.role)
            if self.role in self.owner.query_errors:
                raise OSError("scripted query disconnect")
            if self.role in self.owner.short_queries:
                return 0
            self.queue.extend(self.preflight)
            return 1
        assert data == b"a"
        assert set(self.owner.queries) == set(self.owner.roles), "Arm preceded all queries"
        self.owner.writes.append(self.role)
        if self.role in self.owner.write_errors:
            raise OSError("scripted arm disconnect")
        if self.role in self.owner.short_writes:
            return 0
        if self.role in ("recorder", "probe"):
            self.queue.extend(self.owner.arm_responses.get(self.role, [b"ARMED eeprom-measurement-v1\n"]))
            if self.role == "probe":
                self.queue.extend(self.owner.frame)
        elif self.role == "controller":
            ready = ("READY controller_smoke retry=%d actual_baud=100000; GP2 must be observed LOW then HIGH within 30 seconds\n" % self.owner.case["retry"]).encode()
            self.queue.extend(self.owner.arm_responses.get(self.role, [ready]))
        elif self.role == "host":
            self.queue.extend(self.owner.host_tail)
            self.owner.streams["controller"].queue.extend(self.owner.controller_tail)
            self.owner.streams["recorder"].queue.extend(self.owner.frame)
        return 1

    def close(self):
        self.closed = True


class Rig:
    def __init__(self, case=None, probe=False):
        self.case = dict(case or CASES["paired_instant"])
        self.roles = ["probe"] if probe else list(PORTS)
        self.streams = {role: Stream(self, role, banner(role, self.case)) for role in self.roles}
        self.queries, self.writes, self.opened = [], [], []
        self.query_errors, self.short_queries = set(), set()
        self.arm_responses, self.write_errors, self.short_writes = {}, set(), set()
        self.host_tail = [host_result(self.case)]
        self.controller_tail = [controller_result(self.case)]
        self.frame = [measurement("host-probe" if probe else "recorder8")]
        self.clock = Clock()

    def open(self, role, port):
        assert port.startswith("/dev/cu.fake-")
        self.opened.append(role)
        return self.streams[role]


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory() if TEST_OUTPUT is None else None
        self.root = Path(self.temp.name) if self.temp else TEST_OUTPUT / self._testMethodName
        if not self.temp:
            self.root.mkdir()
        self.count = 0

    def tearDown(self):
        if self.temp:
            self.temp.cleanup()

    def run_rig(self, rig=None, *, ports=None, decoder=fixture_decoder):
        rig = rig or Rig()
        self.count += 1
        output = self.root / ("out-%d" % self.count)
        probe = rig.roles == ["probe"]
        report = c.collect(output, ports or ({"probe": "/dev/cu.fake-probe"} if probe else PORTS),
                           None if probe else rig.case, rig.open, mode="probe" if probe else "trial",
                           provenance={"origin": "synthetic_scripted_transport"},
                           limits=LIMITS, monotonic=rig.clock.now, sleep=rig.clock.sleep, decoder=decoder)
        for role, stream in rig.streams.items():
            if role in report["streams"]:
                self.assertEqual((output / (role + ".raw")).read_bytes(), bytes(stream.received))
        self.assertEqual(report, json.loads((output / "report.json").read_text()))
        self.assertFalse(report["physical_acceptance_verified"])
        return report, output, rig

    def rejected(self, rig, code, **kwargs):
        report, output, _ = self.run_rig(rig, **kwargs)
        self.assertFalse(report["acquisition_ok"], report)
        self.assertEqual(report["status"], "rejected")
        self.assertEqual(report["error"]["code"], code, report.get("error"))
        return report, output

    def test_fragmented_binary_preserved_arm_order_and_no_physical_claim(self):
        report, output, rig = self.run_rig()
        self.assertTrue(report["acquisition_ok"], report.get("error"))
        self.assertEqual(rig.writes, ["recorder", "controller", "host"])
        self.assertEqual(rig.queries, list(PORTS))
        self.assertEqual([item["role"] for item in report["queries"]], list(PORTS))
        self.assertTrue(all(item["outcome"] == "written" for item in report["queries"]))
        self.assertEqual(report["streams"]["host"]["host_event_end_count"], 2)
        self.assertEqual(report["drain"]["reason"], "quiet_interval")
        self.assertEqual((output / "recorder.raw").read_bytes(), banner("recorder", rig.case) + b"ARMED eeprom-measurement-v1\n" + rig.frame[0])
        self.assertTrue(all(s.closed for s in rig.streams.values()))

    def test_probe_has_one_explicit_arm(self):
        report, _, rig = self.run_rig(Rig(probe=True))
        self.assertTrue(report["acquisition_ok"], report.get("error"))
        self.assertEqual(rig.writes, ["probe"])
        self.assertEqual(rig.queries, ["probe"])

    def test_actual_decoder_accepts_only_acquisition_for_idle_recorder_and_probe(self):
        for probe in (False, True):
            with self.subTest(probe=probe):
                rig = Rig(probe=probe)
                rig.frame = [idle_measurement("host-probe" if probe else "recorder8")]
                report, output, _ = self.run_rig(rig, decoder=c.measurement_decoder)
                self.assertTrue(report["acquisition_ok"], report.get("error"))
                self.assertEqual(json.loads((output / "measurement.json").read_text())["status"], "accepted")
                self.assertFalse(report["physical_acceptance_verified"])

    def test_actual_decoder_richer_synthetic_waveforms(self):
        from measurement_test import make_export
        for probe in (False, True):
            with self.subTest(probe=probe):
                rig = Rig(probe=probe)
                rig.frame = [make_export("host-probe" if probe else "recorder8", prefix=b"")]
                report, _, _ = self.run_rig(rig, decoder=c.measurement_decoder)
                self.assertTrue(report["acquisition_ok"], report.get("error"))

    def test_actual_decoder_rejects_crc_corruption(self):
        rig = Rig()
        raw = bytearray(idle_measurement("recorder8"))
        start = raw.index(b"\n") + 1
        raw[start + 150] ^= 1
        rig.frame = [bytes(raw)]
        _, output = self.rejected(rig, "measurement_rejected", decoder=c.measurement_decoder)
        self.assertEqual(json.loads((output / "measurement.json").read_text())["error"]["code"], "crc_mismatch")

    def test_actual_decoder_rejects_loss(self):
        rig = Rig()
        rig.frame = [idle_measurement("recorder8").replace(b'"loss_flags":0', b'"loss_flags":1')]
        _, output = self.rejected(rig, "measurement_rejected", decoder=c.measurement_decoder)
        self.assertEqual(json.loads((output / "measurement.json").read_text())["error"]["code"], "capture_loss")

    def test_crlf_text_framing_preserves_binary(self):
        rig = Rig(probe=True)
        raw = idle_measurement("host-probe")
        header, rest = raw.split(b"\n", 1)
        payload = rest[:4000]
        rig.frame = [header + b"\r\n" + payload + b"\r\nEND eeprom-measurement-v1\r\n"]
        rig.streams["probe"].preflight[0] = rig.streams["probe"].preflight[0].replace(b"\n", b"\r\n")
        rig.arm_responses["probe"] = [b"ARMED eeprom-measurement-v1\r\n"]
        report, _, _ = self.run_rig(rig, decoder=c.measurement_decoder)
        self.assertTrue(report["acquisition_ok"], report.get("error"))

    def test_all_declared_metadata_and_expected_negative_host_results(self):
        for name, case in CASES.items():
            with self.subTest(case=name):
                report, _, _ = self.run_rig(Rig(case))
                self.assertTrue(report["acquisition_ok"], report.get("error"))

    def test_duplicate_ports_open_nothing(self):
        rig = Rig()
        self.rejected(rig, "duplicate_ports", ports={k: "/dev/cu.fake-same" for k in PORTS})
        self.assertEqual(rig.opened, [])

    def test_alias_ports_open_nothing(self):
        rig = Rig()
        with patch.object(Path, "resolve", return_value=Path("/dev/cu.fake-canonical")):
            self.rejected(rig, "duplicate_ports")
        self.assertEqual(rig.opened, [])

    def test_wrong_host_policy_prevents_all_arming(self):
        rig = Rig()
        rig.streams["host"].preflight = [banner("host", dict(rig.case, policy=2))]
        self.rejected(rig, "configuration_mismatch")
        self.assertEqual(rig.writes, [])

    def test_legacy_host_without_end_profile_is_refused(self):
        rig = Rig()
        rig.streams["host"].preflight = [banner("host", rig.case).replace(b" profile=bringup-v1", b"")]
        self.rejected(rig, "configuration_mismatch")
        self.assertEqual(rig.writes, [])

    def test_wrong_recorder_role_prevents_arming(self):
        rig = Rig()
        rig.streams["recorder"].preflight = [banner("probe", rig.case)]
        self.rejected(rig, "configuration_mismatch")
        self.assertEqual(rig.writes, [])

    def test_wrong_banner_role_prevents_arming(self):
        rig = Rig()
        rig.streams["host"].preflight = [banner("controller", rig.case)]
        self.rejected(rig, "banner")
        self.assertEqual(rig.writes, [])

    def test_recorder_arm_failure_never_arms_controller_or_host(self):
        rig = Rig()
        rig.arm_responses["recorder"] = [b"ERROR capture initialization\n"]
        self.rejected(rig, "unexpected_text")
        self.assertEqual(rig.writes, ["recorder"])

    def test_controller_disconnect_never_arms_host(self):
        rig = Rig()
        rig.arm_responses["controller"] = [OSError("USB disconnected")]
        self.rejected(rig, "io_or_decoder_error")
        self.assertEqual(rig.writes, ["recorder", "controller"])

    def test_controller_ready_wrong_retry_never_arms_host(self):
        rig = Rig()
        rig.arm_responses["controller"] = [b"READY controller_smoke retry=1 actual_baud=100000; GP2 must be observed LOW then HIGH within 30 seconds\n"]
        self.rejected(rig, "configuration_mismatch")
        self.assertEqual(rig.writes, ["recorder", "controller"])

    def test_arm_write_exception_is_not_retried(self):
        rig = Rig()
        rig.write_errors.add("recorder")
        report, _ = self.rejected(rig, "io_or_decoder_error")
        self.assertEqual(rig.writes, ["recorder"])
        self.assertEqual(report["writes"][0]["outcome"], "attempted")

    def test_arm_short_write_is_not_retried(self):
        rig = Rig()
        rig.short_writes.add("recorder")
        self.rejected(rig, "short_write")
        self.assertEqual(rig.writes, ["recorder"])

    def test_query_disconnect_prevents_every_arm_and_is_not_retried(self):
        rig = Rig()
        rig.query_errors.add("controller")
        report, _ = self.rejected(rig, "io_or_decoder_error")
        self.assertEqual(rig.opened, list(PORTS))
        self.assertEqual(rig.queries, ["host", "controller"])
        self.assertEqual(rig.writes, [])
        self.assertEqual(report["writes"], [])
        self.assertEqual(report["queries"][-1]["outcome"], "attempted")

    def test_short_query_prevents_every_arm_and_is_not_retried(self):
        rig = Rig()
        rig.short_queries.add("recorder")
        report, _ = self.rejected(rig, "short_query_write")
        self.assertEqual(rig.queries, list(PORTS))
        self.assertEqual(rig.writes, [])
        self.assertEqual(report["queries"][-1]["returned_bytes"], 0)

    def test_probe_query_failure_prevents_arm(self):
        rig = Rig(probe=True)
        rig.short_queries.add("probe")
        self.rejected(rig, "short_query_write")
        self.assertEqual(rig.queries, ["probe"])
        self.assertEqual(rig.writes, [])

    def test_truncated_payload_explicit_eof(self):
        rig = Rig()
        rig.frame = [rig.frame[0][:-500], None]
        self.rejected(rig, "unexpected_eof")

    def test_truncated_payload_quiet_is_not_eof(self):
        rig = Rig()
        rig.frame = [rig.frame[0][:-500]]
        self.rejected(rig, "phase_timeout")

    def test_bad_crc_rejected_by_decoder(self):
        rig = Rig()
        rig.frame = [measurement(crc32="00000000")]
        self.rejected(rig, "measurement_rejected")

    def test_loss_rejected_by_decoder(self):
        rig = Rig()
        rig.frame = [measurement(loss_flags=1)]
        self.rejected(rig, "measurement_rejected")

    def test_extra_bytes_after_recorder_trailer_preserved_rejected(self):
        rig = Rig()
        rig.frame.append(b"unexpected\x00\n")
        self.rejected(rig, "extra_bytes")

    def test_extra_bytes_after_host_end(self):
        rig = Rig()
        rig.host_tail[0] += b"\n"
        self.rejected(rig, "extra_bytes")

    def test_missing_host_end_does_not_accept_quiet(self):
        rig = Rig()
        rig.host_tail[0] = rig.host_tail[0].split(b"END eeprom-host-v1")[0]
        self.rejected(rig, "phase_timeout")

    def test_host_end_count_mismatch(self):
        rig = Rig()
        rig.host_tail[0] = rig.host_tail[0].replace(b"events=2", b"events=3")
        self.rejected(rig, "event_count")

    def test_unexpected_host_failure_saved(self):
        rig = Rig()
        rig.host_tail = [host_result(dict(rig.case, expected_host_error="timeout"))]
        self.rejected(rig, "unexpected_host_failure")

    def test_host_capture_loss_saved(self):
        rig = Rig()
        rig.host_tail[0] = rig.host_tail[0].replace(b'"capture_loss":0', b'"capture_loss":1')
        self.rejected(rig, "host_loss")

    def test_unarmed_timeout(self):
        rig = Rig()
        rig.streams["host"].preflight = []
        self.rejected(rig, "phase_timeout")
        self.assertEqual(rig.writes, [])

    def test_premature_measurement_export_never_arms_host(self):
        rig = Rig()
        rig.arm_responses["recorder"] = [b"ARMED eeprom-measurement-v1\n" + rig.frame[0]]
        rig.frame = []
        # The full 160 kB export may still be draining while READY arrives, so
        # use a zero-byte declared frame to expose early completion immediately.
        rig.arm_responses["recorder"] = [b"ARMED eeprom-measurement-v1\n" + line(dict(format=c.FORMAT, profile="recorder8", bytes=0)) + b"\nEND eeprom-measurement-v1\n"]
        self.rejected(rig, "out_of_order")
        self.assertNotIn("host", rig.writes)

    def test_oversized_payload_declaration(self):
        rig = Rig()
        rig.frame = [measurement(bytes=160001)]
        self.rejected(rig, "payload_length")

    def test_duplicate_json_keys(self):
        rig = Rig()
        rig.frame[0] = rig.frame[0].replace(b'"bytes":160000', b'"bytes":160000,"bytes":160000')
        self.rejected(rig, "duplicate_json_key")

    def test_text_line_cap(self):
        rig = Rig()
        rig.streams["host"].preflight = [b"x" * (c.LINE_CAP + 1)]
        self.rejected(rig, "line_cap")
        self.assertEqual(rig.writes, [])

    def test_total_byte_cap_preserves_first_excess_byte(self):
        rig = Rig()
        rig.streams["host"].preflight = [b"\n" * (c.TEXT_CAP + 100)]
        report, _ = self.rejected(rig, "byte_cap")
        self.assertEqual(report["streams"]["host"]["bytes"], c.TEXT_CAP + 1)
        self.assertEqual(rig.writes, [])

    def test_explicit_clean_eof_after_all_terminal_records(self):
        rig = Rig()
        rig.host_tail.append(None)
        rig.controller_tail.append(None)
        rig.frame.append(None)
        report, _, _ = self.run_rig(rig)
        self.assertTrue(report["acquisition_ok"], report.get("error"))
        self.assertEqual(report["drain"]["reason"], "explicit_eof")

    def test_open_exception_preserves_report_without_arm(self):
        rig = Rig()
        def broken(role, port):
            del role, port
            raise OSError("scripted permission error")
        rig.open = broken
        self.rejected(rig, "io_or_decoder_error")
        self.assertEqual(rig.writes, [])

    def test_existing_output_refusal_preserves_bytes_mtime_no_open(self):
        output = self.root / "existing"
        output.mkdir()
        sentinel = output / "report.json"
        sentinel.write_bytes(b"existing evidence\n")
        before = sentinel.read_bytes(), sentinel.stat().st_mtime_ns
        rig = Rig()
        with self.assertRaises(FileExistsError):
            c.collect(output, PORTS, rig.case, rig.open)
        self.assertEqual(before, (sentinel.read_bytes(), sentinel.stat().st_mtime_ns))
        self.assertEqual(rig.opened, [])

    def test_import_and_fake_tests_never_import_pyserial(self):
        result = subprocess.run([sys.executable, "-c", "import sys; import collect; assert 'serial' not in sys.modules"],
                                cwd=HERE, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(os.name == "posix", "OS pseudo-terminals require a POSIX platform")
    def test_owned_os_pty_pyserial_adapter_not_usb(self):
        import pty
        import select
        import tty
        import serial
        from measurement_test import make_export
        case = CASES["paired_instant"]
        owned, opened, sent = {}, {}, {}
        peers, peer_errors, order, query_roles = [], [], [], []
        stop, trigger, order_lock = threading.Event(), threading.Event(), threading.Lock()
        frame = make_export("recorder8", prefix=b"")

        def emit(role, data):
            master = owned[role][0]
            offset, deadline = 0, time.monotonic() + 3
            while offset < len(data):
                if stop.is_set() or time.monotonic() >= deadline:
                    raise RuntimeError("PTY peer write deadline")
                _, writable, _ = select.select([], [master], [], .02)
                if not writable:
                    continue
                try:
                    count = os.write(master, data[offset:offset + 997])
                except BlockingIOError:
                    continue
                sent[role].extend(data[offset:offset + count])
                offset += count

        def peer(role):
            try:
                if not opened[role].wait(3):
                    raise RuntimeError("PTY port was not opened")

                def receive_command(expected):
                    deadline = time.monotonic() + 3
                    command = bytearray()
                    while not command:
                        if stop.is_set() or time.monotonic() >= deadline:
                            raise RuntimeError("PTY command deadline")
                        readable, _, _ = select.select([owned[role][0]], [], [], .02)
                        if readable:
                            command.extend(os.read(owned[role][0], 16))
                    if command != expected:
                        raise RuntimeError("PTY peer received unexpected command: " + repr(command))

                receive_command(b"?")
                if not all(event.is_set() for event in opened.values()):
                    raise RuntimeError("PTY query preceded all serial opens")
                with order_lock:
                    query_roles.append(role)
                emit(role, banner(role, case))
                receive_command(b"a")
                with order_lock:
                    if set(query_roles) != set(PORTS):
                        raise RuntimeError("PTY arm preceded all preparation queries")
                    order.append(role)
                if role == "recorder":
                    emit(role, b"ARMED eeprom-measurement-v1\n")
                elif role == "controller":
                    emit(role, b"READY controller_smoke retry=0 actual_baud=100000; GP2 must be observed LOW then HIGH within 30 seconds\n")
                else:
                    trigger.set()
                if not trigger.wait(3):
                    raise RuntimeError("PTY synthetic trigger deadline")
                emit(role, frame if role == "recorder" else host_result(case) if role == "host" else controller_result(case))
                if not stop.wait(5):
                    raise RuntimeError("PTY peer cleanup deadline")
            except Exception as exc:
                peer_errors.append((role, str(exc)))

        def opener(role, explicit_port):
            self.assertEqual(explicit_port, PORTS[role])
            # The only opened path comes directly from this test's openpty().
            device = serial.Serial(owned[role][2], baudrate=115200, timeout=0,
                                   write_timeout=1, exclusive=True)
            opened[role].set()
            return device

        try:
            for role in PORTS:
                master, slave = pty.openpty()
                tty.setraw(slave)
                os.set_blocking(master, False)
                owned[role] = (master, slave, os.ttyname(slave))
                opened[role], sent[role] = threading.Event(), bytearray()
            for role in PORTS:
                thread = threading.Thread(target=peer, args=(role,), name="owned-pty-" + role)
                peers.append(thread)
                thread.start()
            output = self.root / "os-pty-acquisition"
            report = c.collect(output, PORTS, case, opener, case_id="paired_instant",
                               provenance={"origin": "synthetic_owned_os_pty_not_usb", "pyserial_version": serial.VERSION},
                               limits=c.Limits(preflight_s=3, arm_s=2, trial_s=5, quiet_s=.05,
                                               drain_s=.5, total_s=12, poll_s=.001))
        finally:
            stop.set()
            for thread in peers:
                thread.join(timeout=2)
            for master, slave, _ in owned.values():
                os.close(master)
                os.close(slave)
        self.assertFalse(any(thread.is_alive() for thread in peers), "Owned PTY peers did not exit")
        self.assertEqual(peer_errors, [])
        self.assertTrue(report["acquisition_ok"], report.get("error"))
        self.assertFalse(report["physical_acceptance_verified"])
        self.assertEqual(order, ["recorder", "controller", "host"])
        self.assertEqual(sorted(query_roles), sorted(PORTS))
        self.assertEqual(len(report["queries"]), 3)
        self.assertEqual(report["streams"]["host"]["host_event_end_count"], 2)
        for role, data in sent.items():
            self.assertEqual((output / (role + ".raw")).read_bytes(), bytes(data))
        decoded = json.loads((output / "measurement.json").read_text())
        self.assertEqual(decoded["status"], "accepted")
        self.assertEqual(decoded["header"]["fixture_origin"], "synthetic, not measured")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--output", type=Path)
    args, remaining = parser.parse_known_args()
    if args.output:
        TEST_OUTPUT = args.output.resolve()
        TEST_OUTPUT.mkdir(parents=True, exist_ok=False)
    program = unittest.main(argv=[sys.argv[0], *remaining], verbosity=2, exit=False)
    if TEST_OUTPUT:
        result = program.result
        report = dict(status="passed" if result.wasSuccessful() else "failed", tests_run=result.testsRun,
                      failures=[str(test) for test, _ in result.failures], errors=[str(test) for test, _ in result.errors],
                      skipped=[dict(test=str(test), reason=reason) for test, reason in result.skipped],
                      physical_acquisition=False, scope="Synthetic streams and newly allocated local OS PTYs; no USB devices opened.",
                      sources={name: c.digest(HERE / name) for name in
                               ("collect.py", "test_collect.py", "measurement_decode.py", "measurement_test.py", "cases.json")},
                      acquisitions={str(p.relative_to(TEST_OUTPUT)): c.digest(p) for p in TEST_OUTPUT.rglob("report.json")})
        (TEST_OUTPUT / "tests.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    raise SystemExit(0 if program.result.wasSuccessful() else 1)
