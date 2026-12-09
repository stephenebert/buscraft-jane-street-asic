#!/usr/bin/env python3
"""One-shot, explicitly addressed USB acquisition. Importing this opens no ports.

Transport contract: read(n) returns <= n bytes without blocking; b'' means no
data yet, None is an explicit clean stream EOF. write(b'?') / write(b'a') finish within a
bounded transport timeout and return 1. Exceptions mean failure, never retry.
Real pyserial is imported only by the live CLI after argument validation.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import re
import time

HERE = Path(__file__).resolve().parent
FORMAT = "eeprom-measurement-v1"
PROFILES = {
    "recorder8": dict(sample_hz=10000000, sample_bits=8, sample_base_gpio=0,
                      trigger_gpio=2, words=40000, payload_bytes=160000),
    "host-probe": dict(sample_hz=20000000, sample_bits=1, sample_base_gpio=28,
                       trigger_gpio=20, words=1000, payload_bytes=4000),
}
TEXT_CAP = 65536
LINE_CAP = 8192


class AcquisitionError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def require(condition, code, message):
    if not condition:
        raise AcquisitionError(code, message)


def unique(pairs):
    answer = {}
    for key, value in pairs:
        require(key not in answer, "duplicate_json_key", "Duplicate JSON key: " + key)
        answer[key] = value
    return answer


def json_object(data):
    def invalid(value):
        raise AcquisitionError("invalid_json", "Non-JSON numeric constant: " + value)
    try:
        obj = json.loads(data, object_pairs_hook=unique, parse_constant=invalid)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise AcquisitionError("invalid_json", str(exc)) from exc
    require(type(obj) is dict, "invalid_json", "Expected a JSON object")
    return obj


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class Limits:
    preflight_s: float = 45.0
    arm_s: float = 5.0
    trial_s: float = 35.0
    quiet_s: float = 0.5
    drain_s: float = 2.0
    total_s: float = 100.0
    poll_s: float = 0.002

    def validate(self):
        require(all(type(v) in (int, float) and math.isfinite(v) and 0 < v <= 600
                    for v in asdict(self).values()), "invalid_limits", "Timeouts must be finite, positive and <= 600 seconds")
        require(self.poll_s <= self.quiet_s <= self.drain_s <= self.total_s,
                "invalid_limits", "Require poll <= quiet <= drain <= total")


def validate_case(case):
    require(type(case) is dict, "invalid_case", "A trial requires an explicit case specification")
    for key in ("policy", "mask", "decision_us", "retry"):
        require(type(case.get(key)) is int, "invalid_case", "Missing integer case field: " + key)
    require(case["policy"] in (1, 2) and case["mask"] in (1, 2, 3) and
            case["retry"] in (0, 1) and 0 <= case["decision_us"] <= 30000 and
            type(case.get("stall_us", 0)) is int and 0 <= case.get("stall_us", 0) <= 30000,
            "invalid_case", "Unsupported policy/mask/retry/decision/stall")
    require(bool(case["mask"] & case["policy"]), "invalid_case", "Policy is disabled by model mask")
    require(type(case.get("expected_host_error")) is str, "invalid_case", "Require expected_host_error")
    if "expected_model_error" in case:
        require(type(case["expected_model_error"]) is str, "invalid_case", "expected_model_error must be text")


def validate_ports(ports, mode):
    expected = {"probe"} if mode == "probe" else {"host", "controller", "recorder"}
    require(mode in ("trial", "probe") and set(ports) == expected,
            "ports", "Supply exactly the explicit ports for one mode")
    require(all(type(p) is str and p.startswith("/dev/cu.") for p in ports.values()),
            "ports", "Use explicit macOS /dev/cu.* ports; no discovery or defaults")
    normalized = [str(Path(p).resolve()) for p in ports.values()]
    require(len(set(normalized)) == len(normalized), "duplicate_ports", "Roles must use distinct device paths")
    # Reject aliases that exist and refer to the same device, without opening it.
    identities = [(Path(p).stat().st_dev, Path(p).stat().st_ino, Path(p).stat().st_rdev)
                  for p in ports.values() if Path(p).exists()]
    require(len(identities) == len(set(identities)), "duplicate_ports", "Two paths identify the same device")


def fields(line, prefix):
    require(line.startswith(prefix + " "), "banner", "Wrong preparation banner")
    result = {}
    for token in line[len(prefix) + 1:].split():
        require("=" in token, "banner", "Malformed banner token: " + token)
        key, value = token.split("=", 1)
        require(key not in result, "banner", "Duplicate banner field: " + key)
        result[key] = value
    return result


def matching(actual, expected, label):
    for key, value in expected.items():
        require(actual.get(key) == str(value), "configuration_mismatch",
                "%s %s: expected %s, received %r" % (label, key, value, actual.get(key)))


class Channel:
    def __init__(self, role, path, case):
        self.role, self.case = role, case
        self.profile = "host-probe" if role == "probe" else "recorder8"
        self.measurement = role in ("recorder", "probe")
        self.cap = TEXT_CAP + LINE_CAP + PROFILES[self.profile]["payload_bytes"] + 64 if self.measurement else TEXT_CAP
        self.path, self.stream = path, path.open("xb")
        self.raw = bytearray()
        self.pos = 0
        self.banner = None
        self.query_sent = False
        self.arm_sent = False
        self.armed = False
        self.result = None
        self.events = []
        self.event_end_count = None
        self.frame_header = None
        self.payload_start = None
        self.complete = False
        self.eof = False

    def receive(self, data):
        # Persist before parsing, including the byte that exposes cap violation.
        self.stream.write(data)
        self.stream.flush()
        self.raw.extend(data)
        require(len(self.raw) <= self.cap, "byte_cap", self.role + " exceeded its byte cap")
        if self.complete:
            raise AcquisitionError("extra_bytes", self.role + " supplied bytes after its terminal record")
        while self.payload_start is None:
            require(not (self.complete and self.pos < len(self.raw)), "extra_bytes",
                    self.role + " supplied bytes after its terminal record")
            end = self.raw.find(b"\n", self.pos)
            require((end - self.pos if end >= 0 else len(self.raw) - self.pos) <= LINE_CAP,
                    "line_cap", self.role + " exceeded its line cap")
            if end < 0:
                return
            line = bytes(self.raw[self.pos:end]).removesuffix(b"\r")
            self.pos = end + 1
            if self.measurement and line.startswith(b"{"):
                require(self.armed, "out_of_order", "Measurement export preceded ARMED")
                header = json_object(line)
                require(header.get("format") == FORMAT and header.get("profile") == self.profile,
                        "wrong_role", "Wrong measurement export format/profile")
                count = header.get("bytes")
                require(type(count) is int and 0 <= count <= PROFILES[self.profile]["payload_bytes"],
                        "payload_length", "Measurement payload length is invalid")
                self.frame_header, self.payload_start = header, self.pos
                break
            try:
                self.line(line.decode("utf-8"))
            except UnicodeDecodeError as exc:
                raise AcquisitionError("invalid_text", self.role + " emitted non-UTF8 text") from exc
        body_end = self.payload_start + self.frame_header["bytes"]
        if len(self.raw) < body_end:
            return
        trailing = bytes(self.raw[body_end:])
        trailers = [b"\nEND " + FORMAT.encode() + b"\n", b"\r\nEND " + FORMAT.encode() + b"\r\n"]
        require(any(t.startswith(trailing) or trailing.startswith(t) for t in trailers),
                "trailer", "Invalid measurement END framing")
        for trailer in trailers:
            if trailing.startswith(trailer):
                require(trailing == trailer, "extra_bytes", "Bytes follow measurement END framing")
                self.complete = True
                self.pos = len(self.raw)
                return

    def line(self, line):
        if not line:
            return
        if line.startswith("EEPROM_"):
            require(self.query_sent and self.banner is None and not self.arm_sent,
                    "duplicate_banner", "Device restarted, repeated banner or was not queried")
            if self.role == "host":
                values = fields(line, "EEPROM_HOST_PREPARATION")
                expected = {key: self.case[key] for key in ("policy", "mask", "decision_us")}
                expected.update(guard_cycles=4000, sample_hz=20000000, physical_timing_verified=0,
                                profile="bringup-v1")
                values.setdefault("stall_us", "0")
                expected["stall_us"] = self.case.get("stall_us", 0)
            elif self.role == "controller":
                values = fields(line, "EEPROM_CONTROLLER_SMOKE")
                expected = dict(retry=self.case["retry"], clk_sys=120000000, bus_hz=100000,
                                addr="0x50", offset="0x03", value="0xca", trigger="GP2", done="GP3",
                                sda="GP4", scl="GP5", trigger_window_us=30000000, io_budget_us=9000,
                                case_budget_us=10000, inter_transfer_gap_us=100, retry_delay_us=5000)
            else:
                values = fields(line, "EEPROM_MEASUREMENT_PREPARATION")
                expected = {k: v for k, v in PROFILES[self.profile].items() if k != "payload_bytes"}
                expected["profile"] = self.profile
            matching(values, expected, self.role)
            self.banner = values
        elif line.startswith("ARMED"):
            require(self.measurement and self.arm_sent and not self.armed and
                    line == "ARMED " + FORMAT, "out_of_order", "Unexpected ARMED marker on " + self.role)
            self.armed = True
        elif line.startswith("READY"):
            require(self.role == "controller" and self.arm_sent and not self.armed,
                    "out_of_order", "Unexpected READY marker on " + self.role)
            match = re.fullmatch(r"READY controller_smoke retry=([01]) actual_baud=(\d+); GP2 must be observed LOW then HIGH within 30 seconds", line)
            require(match is not None and int(match[1]) == self.case["retry"] and
                    int(match[2]) == 100000, "configuration_mismatch", "Controller READY differs from selected case")
            self.armed = True
        elif line.startswith("{"):
            require(not self.measurement and self.arm_sent and self.result is None,
                    "out_of_order", "Unexpected or duplicate result on " + self.role)
            self.result = json_object(line)
            self.validate_result()
            self.complete = self.role == "controller"
        elif line.startswith("event "):
            require(self.role == "host" and self.result is not None,
                    "out_of_order", "Host event must follow host result")
            match = re.fullmatch(r"event kind=(\d+) cycle=(\d+) value=(\d+)", line)
            require(match is not None, "event", "Malformed host event")
            kind, cycle, value = map(int, match.groups())
            require(1 <= kind <= 8 and cycle < 2**64 and value < 2**32 and len(self.events) < 128,
                    "event", "Host event exceeds defined limits")
            self.events.append(dict(kind=kind, cycle=cycle, value=value))
        elif line.startswith("END "):
            match = re.fullmatch(r"END eeprom-host-v1 events=(\d+)", line)
            require(self.role == "host" and self.result is not None and match is not None,
                    "out_of_order", "Unexpected host END marker")
            require(int(match[1]) == len(self.events), "event_count", "Host END count differs from received events")
            self.event_end_count = int(match[1])
            self.complete = True
        elif ((self.role == "host" and line == "Arm controller and recorder first; then send a to this host. Reset is low.") or
              (self.role == "controller" and line == "ARM: send literal a")) and self.banner is not None and self.result is None:
            pass
        else:
            raise AcquisitionError("unexpected_text", "Unexpected %s text: %r" % (self.role, line[:200]))

    def validate_result(self):
        r = self.result
        if self.role == "host":
            require(r.get("role") == "host", "wrong_role", "Host port emitted another role")
            for key in ("transport_ok", "read_valid", "event_overflow"):
                require(type(r.get(key)) is bool, "result_fields", "Host boolean missing: " + key)
            for key in ("commands", "transfers", "nacks", "decisions", "read_byte", "selected",
                        "elapsed_us", "captured_words", "capture_loss"):
                require(type(r.get(key)) is int and r[key] >= 0, "result_fields", "Host integer missing: " + key)
            require(r["read_byte"] <= 255 and r["selected"] <= 2 and r["captured_words"] <= 20000,
                    "result_fields", "Host value exceeds profile bounds")
            require(r["capture_loss"] == 0 and not r["event_overflow"], "host_loss", "Host reports capture/event loss")
            require(r.get("error") == self.case["expected_host_error"], "unexpected_host_failure",
                    "Host error differs from the explicitly requested case")
            require(r.get("model_error") == self.case.get("expected_model_error", "ok"),
                    "unexpected_model_failure", "Host model error differs from case")
            require(r["transport_ok"] == (r["error"] == "ok"), "result_fields", "Contradictory host success/error")
        else:
            require(r.get("experiment") == "rp2040_eeprom_smoke", "wrong_role", "Controller port emitted another role")
            require(type(r.get("retry_enabled")) is int and r["retry_enabled"] == self.case["retry"],
                    "configuration_mismatch", "Controller result retry differs from case")
            for key in ("trigger_seen", "trigger_wait_us", "case_start_us", "program_called", "program_begin_us",
                        "program_end_us", "program_to_read_gap_us", "attempts", "retry_wait_us",
                        "release_elapsed_us", "done_elapsed_us", "case_budget_ok", "released_levels_sda_bit0_scl_bit1"):
                require(type(r.get(key)) is int and r[key] >= 0, "result_fields", "Controller integer missing: " + key)
            require(type(r.get("program_ret")) is int and type(r.get("terminal_phase")) is str,
                    "result_fields", "Missing controller return/terminal phase")
            require(r["trigger_seen"] == 1 and r["case_budget_ok"] == 1,
                    "controller_failure", "Controller reports trigger/budget failure")
            require(r["program_called"] in (0, 1) and r["attempts"] <= 2 and
                    r["released_levels_sda_bit0_scl_bit1"] <= 3,
                    "result_fields", "Controller flag/count out of bounds")
            require(type(r.get("read_attempts")) is list and len(r["read_attempts"]) == 2,
                    "result_fields", "Require both controller attempt records")
            for attempt in r["read_attempts"]:
                require(type(attempt) is dict, "result_fields", "Invalid attempt")
                for key in ("pointer_called", "pointer_ret", "pointer_begin_us", "pointer_end_us", "read_called",
                            "read_ret", "read_begin_us", "read_end_us", "byte", "read_stop_seen"):
                    require(type(attempt.get(key)) is int, "result_fields", "Missing attempt field: " + key)
                require(attempt["pointer_called"] in (0, 1) and attempt["read_called"] in (0, 1) and
                        attempt["read_stop_seen"] in (0, 1) and 0 <= attempt["byte"] <= 255,
                        "result_fields", "Attempt flag/value out of bounds")


def measurement_decoder(path):
    source = HERE / "measurement_decode.py"
    spec = importlib.util.spec_from_file_location("eeprom_measurement_decoder", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.audit_file(path)


def collect(output, ports, case, opener, *, mode="trial", case_id=None, provenance=None,
            limits=Limits(), monotonic=time.monotonic, sleep=time.sleep, decoder=measurement_decoder):
    """Acquire once; write report even on failure. Never retry a command or open.

    opener(role, explicit_port) is injected; its transport supplies read/write/
    close. The real implementation is constructed only inside main().
    """
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    report = dict(schema="eeprom-bringup-acquisition-v1", status="rejected", acquisition_ok=False,
                  mode=mode, case_id=case_id, case=case, ports=ports, provenance=provenance or {},
                  physical_acceptance_verified=False, flashed_image_identity_verified=False,
                  limits=asdict(limits), collector_sha256=digest(Path(__file__)), queries=[], writes=[], streams={},
                  completion_convention="Exact measurement frame, host END with event count and controller JSON; bounded quiet guard checks subsequent bytes.",
                  host_event_log_completeness="Requires END eeprom-host-v1 with matching received event count.")
    channels, transports = {}, {}
    start = monotonic()
    phase = "configuration"
    try:
        limits.validate()
        validate_ports(ports, mode)
        if mode == "trial":
            validate_case(case)
        require(callable(opener) and callable(decoder), "configuration", "Missing transport/decoder")
        for role, port in ports.items():
            channels[role] = Channel(role, output / (role + ".raw"), case)
            phase = "open_" + role
            transports[role] = opener(role, port)
        # pyserial 3.5 asserts DTR before its open-time input purge. Query only
        # after every open has completed, so firmware emits fresh metadata after
        # all those purges. '?' is nonarming and is never sent again or retried.
        for role, channel in channels.items():
            phase = "query_" + role
            require(monotonic() - start <= limits.total_s, "total_timeout", "Whole acquisition deadline expired")
            channel.query_sent = True
            query = dict(role=role, hex="3f", time_s=monotonic() - start, outcome="attempted")
            report["queries"].append(query)
            count = transports[role].write(b"?")
            query["returned_bytes"] = count
            require(type(count) is int and count == 1, "short_query_write", "Preparation query not fully written")
            query["outcome"] = "written"
        phase, phase_start = "preflight", monotonic()
        last_clock, last_data, drain_start = phase_start, phase_start, None

        def arm(role):
            channel = channels[role]
            require(channel.banner is not None and not channel.arm_sent, "out_of_order", "Cannot arm " + role)
            # Record intent before write: a failed/partial write is never retried.
            channel.arm_sent = True
            item = dict(role=role, hex="61", time_s=monotonic() - start, outcome="attempted")
            report["writes"].append(item)
            count = transports[role].write(b"a")
            item["returned_bytes"] = count
            require(type(count) is int and count == 1, "short_write", "Arm command not fully written")
            item["outcome"] = "written"

        while True:
            now = monotonic()
            require(now >= last_clock, "clock", "Collector monotonic clock moved backwards")
            last_clock = now
            require(now - start <= limits.total_s, "total_timeout", "Whole acquisition deadline expired")
            drained = True
            for role, channel in channels.items():
                if channel.eof:
                    continue
                # Bounded fair drain of available data. Do not arm a later role
                # while already queued diagnostic bytes remain unexamined.
                for _ in range(32):
                    cap = min(4096, channel.cap - len(channel.raw) + 1)
                    data = transports[role].read(cap)
                    require(data is None or type(data) is bytes, "transport_contract", "read must return bytes or explicit EOF")
                    if data is None:
                        channel.eof = True
                        require(channel.complete, "unexpected_eof", role + " ended before its required result/frame")
                        break
                    if not data:
                        break
                    require(len(data) <= cap, "transport_contract", "Transport returned more bytes than requested")
                    channel.receive(data)
                    last_data = monotonic()
                else:
                    drained = False
            # Complete this polling pass before any arm; a queued failure on any
            # role is considered before advancing the sequence.
            if phase == "preflight" and drained and all(c.banner is not None for c in channels.values()):
                role = "probe" if mode == "probe" else "recorder"
                arm(role)
                phase, phase_start = "measurement_arm", monotonic()
            elif phase == "measurement_arm" and drained and channels["probe" if mode == "probe" else "recorder"].armed:
                if mode == "probe":
                    phase, phase_start = "trial", monotonic()
                else:
                    arm("controller")
                    phase, phase_start = "controller_arm", monotonic()
            elif phase == "controller_arm" and drained and channels["controller"].armed:
                recorder = channels["recorder"]
                require(recorder.payload_start is None and recorder.pos == len(recorder.raw),
                        "out_of_order", "Recorder began exporting before host was armed")
                arm("host")
                phase, phase_start = "trial", monotonic()
            if phase == "trial" and all(c.complete for c in channels.values()):
                phase, phase_start, drain_start = "drain", monotonic(), monotonic()
            if phase == "drain":
                now = monotonic()
                explicit_end = all(c.eof for c in channels.values())
                quiet = now - last_data >= limits.quiet_s
                if explicit_end or quiet:
                    for channel in channels.values():
                        require(channel.pos == len(channel.raw), "truncated_line", "Partial final text line on " + channel.role)
                    if mode == "trial":
                        require(bool(channels["host"].events), "missing_host_events", "No host event log received")
                    report["drain"] = dict(reason="explicit_eof" if explicit_end else "quiet_interval",
                                           elapsed_s=now - drain_start, quiet_s=now - last_data)
                    break
                require(now - drain_start <= limits.drain_s, "drain_timeout", "Output did not become quiet within bounded drain")
            else:
                timeout = limits.preflight_s if phase == "preflight" else limits.trial_s if phase == "trial" else limits.arm_s
                require(monotonic() - phase_start <= timeout, "phase_timeout", "Deadline expired in " + phase)
            sleep(limits.poll_s)
        role = "probe" if mode == "probe" else "recorder"
        phase = "decode"
        decoded = decoder(channels[role].path)
        (output / "measurement.json").write_text(json.dumps(decoded, indent=2, sort_keys=True, allow_nan=False) + "\n")
        report["measurement_report"] = {"path": "measurement.json", "sha256": digest(output / "measurement.json")}
        require(type(decoded) is dict and decoded.get("status") == "accepted", "measurement_rejected",
                "Independent measurement decoder rejected the saved raw export")
        require(decoded.get("input_sha256") == digest(channels[role].path), "measurement_identity",
                "Measurement decoder report does not bind the saved raw input")
        report["status"], report["acquisition_ok"] = "collected", True
    except (Exception, KeyboardInterrupt) as exc:
        report["error"] = dict(code=getattr(exc, "code", "interrupted" if isinstance(exc, KeyboardInterrupt) else "io_or_decoder_error"),
                               phase=phase, message=str(exc), exception=type(exc).__name__)
    finally:
        for role, transport in transports.items():
            try:
                transport.close()
            except Exception as exc:
                report.setdefault("close_errors", []).append(dict(role=role, message=str(exc)))
                report["status"], report["acquisition_ok"] = "rejected", False
        for role, channel in channels.items():
            channel.stream.close()
            report["streams"][role] = dict(path=channel.path.name, bytes=len(channel.raw), sha256=digest(channel.path),
                                           banner=channel.banner, query_sent=channel.query_sent,
                                           arm_sent=channel.arm_sent, armed=channel.armed,
                                           result=channel.result, events=channel.events, explicit_eof=channel.eof,
                                           host_event_end_count=channel.event_end_count,
                                           frame_complete=channel.complete if channel.measurement else None)
        report["elapsed_s"] = monotonic() - start
        (output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-port")
    parser.add_argument("--controller-port")
    parser.add_argument("--recorder-port")
    parser.add_argument("--probe-port")
    parser.add_argument("--case")
    parser.add_argument("--case-manifest", type=Path, default=HERE / "cases.json")
    parser.add_argument("--artifact-manifest", type=Path)
    parser.add_argument("--flash-receipt", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    mode = "probe" if args.probe_port else "trial"
    if mode == "probe":
        if args.case or any((args.host_port, args.controller_port, args.recorder_port)):
            parser.error("--probe-port cannot be combined with a trial case or ports")
        ports, case, provenance = {"probe": args.probe_port}, None, {}
    else:
        if not args.case or not all((args.host_port, args.controller_port, args.recorder_port)):
            parser.error("A trial needs --case and all three explicit ports")
        ports = dict(host=args.host_port, controller=args.controller_port, recorder=args.recorder_port)
        try:
            raw = args.case_manifest.read_bytes()
            manifest = json_object(raw)
            require(manifest.get("schema") == "eeprom-bringup-cases-v1", "invalid_case", "Wrong case manifest schema")
            case = manifest["cases"][args.case]
            validate_case(case)
        except (OSError, KeyError, AcquisitionError) as exc:
            parser.error(str(exc))
        provenance = {"case_manifest": {"path": str(args.case_manifest.resolve()), "sha256": hashlib.sha256(raw).hexdigest()}}
    provenance["origin"] = "explicit_pyserial_acquisition"
    try:
        validate_ports(ports, mode)
        require(not args.output.exists(), "output_exists", "Output exists; choose a fresh directory")
    except AcquisitionError as exc:
        parser.error(str(exc))
    # Copy optional operator metadata before opening USB, binding its exact bytes.
    for key, source in (("artifact_manifest", args.artifact_manifest), ("flash_receipt", args.flash_receipt)):
        if source:
            try:
                data = source.read_bytes()
                require(len(data) <= 1024 * 1024, "metadata_cap", "Metadata exceeds 1 MiB")
                provenance[key] = {"path": str(source.resolve()), "sha256": hashlib.sha256(data).hexdigest(),
                                   "content": json_object(data)}
            except (OSError, AcquisitionError) as exc:
                parser.error(str(exc))

    def open_serial(role, port):
        del role
        import serial  # Optional dependency, reached only for explicit live CLI.
        return serial.Serial(port=port, baudrate=115200, timeout=0, write_timeout=1,
                             exclusive=True)

    print("Opening only the named USB ports. Devices must be freshly reset and waiting for this connection.", flush=True)
    report = collect(args.output, ports, case, open_serial, mode=mode, case_id=args.case, provenance=provenance)
    print("%s: %s (physical acceptance remains unevaluated)" % (report["status"], args.output / "report.json"))
    return 0 if report["acquisition_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
