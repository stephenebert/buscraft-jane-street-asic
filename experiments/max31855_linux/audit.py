#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check Linux observations and their public-pin provenance against the plan.

No firmware generator, driver model or Linux runner is imported. The retained
stage-one public-pin auditor is loaded only after verifying source hashes.
"""

import argparse
import csv
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
import types

REVISION = "50bdc4d44110acb5f45670227b16b9fbbaf08527"
ARCHIVE = "ed4d93d76fcab65e489069efb987bd0dc375d8a6b6a721a9d4c7e8039389c52c"
BASELINE = "39baefd6d366a2acd9d109141b951e8599530738"
PLAN = "ece755b9d43e9e7e5ffcf79165c54be4c5d32152084f19ebffa6291439fb0008"
PROFILE_HASH = "b2ef3217f15c350fc6239035417420b0f8e7adf5da32f312946269c17fdd7e05"
RTL = {
    "src/flex_core.v": "8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4",
    "src/flex_loader.v": "0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325",
    "src/flex_top.v": "6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46",
}
UPSTREAM = {
    "drivers/iio/temperature/maxim_thermocouple.c": "231a9a2817a2dbeac92898576df6a03ead416e09171f1fb45cea63177ded31ff",
    "tools/iio/iio_generic_buffer.c": "a9e4ea2cd4c6f89d367fe390c291481d7cd36cd873ccd0e68b6a378fdc45c5fc",
    "tools/iio/iio_utils.c": "fa47b930d6f38ac51866a1e02b933909bced1c37ae9cd6ea1d3d5b284f729aab",
    "tools/iio/iio_utils.h": "98f0f2739b9c29f0e8b19a629da2904de66666a9ce9594017ed9c890976bb4b1",
    "tools/iio/Makefile": "7db6fcb1d1de5f77d9b47e2e8a0986043dec1d294a368839d3c6cd5ec117a3f4",
    "drivers/iio/trigger/iio-trig-sysfs.c": "c25d39197f0cd5c23f73d304d58e7e690561116f8109e3595873ab77fe21e718",
    "drivers/iio/trigger/Kconfig": "7821655cfb088c06fe49a4917e10072a904048827c64f5ad3c6271f5976766d2",
    "drivers/iio/temperature/Kconfig": "85ee4e21d60c143ad07c1f5b17d97bbaa229b9e10c7e7d5a62d06b7faa305a7c",
}
# Literal expectations from the frozen plan, independent of profiles.json.
PROFILES = {
    "room": ("01941400", 101, 320, 0),
    "negative": ("ff5c1400", -41, 320, 0),
    "hot": ("4e205500", 5000, 1360, 0),
    "cold": ("f060f7f0", -1000, -129, 0),
    "zero": ("00000000", 0, 0, 0),
    "open": ("01951401", 101, 320, 1),
    "short_ground": ("01951402", 101, 320, 2),
    "short_supply": ("01951404", 101, 320, 4),
}
SENSOR_HEX = {
    "room": "aa9c0ecaae903970bb31cbf1e3fb6d09c1321e6aba2db60b77531748123a4ae3",
    "negative": "5201aa1ece0c558f45970b976bc76d2f010667bc33a135de0e76cf87b8fc2209",
    "hot": "f1ba084734807439ea3af45ad9dbd62253f0da5755deabd355b7735f45b27904",
    "cold": "7aa9a8bc7a96c1e5103db76347c48c6d937149b0253936519f22b931467b8b4c",
    "zero": "82b92a0a6074c38c1f9b4251b7d555a2791b4c6539fa9740ab4ce0f7d64b5bd2",
    "open": "277438940f7f0fabd0b164e2b40f56339777067e5ea2520b42105ba3d08d98d0",
    "short_ground": "234b0b4791ad3613790b5884c2cca76029a2cd3d85379f39ec170fc143e2498f",
    "short_supply": "b7107bdc2b2df16c67b217973b4891ae64d4be4614e3d99c6a5379b479e6ff22",
}
UART_HEX = "83357e235b74516b5f505584ed0b2c51a4655a1b26e06a53d28982ce7d8c3790"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


class Checks:
    def __init__(self):
        self.count, self.errors = 0, []

    def check(self, condition, code, **detail):
        self.count += 1
        if not condition:
            self.errors.append(dict(code=code, **detail))

    def result(self, **metrics):
        return dict(passed=not self.errors, checks=self.count, errors=self.errors, metrics=metrics)


def audit_console(text, profile):
    """Observe exact guest outputs; allow only known utility setup lines."""
    checks = Checks()
    check = checks.check
    predictions = Checks()
    predict = predictions.check
    raw, tc, cj, detail = PROFILES[profile]
    text = text.replace("\r", "")
    check(text.count("MAX31855_LINUX_BEGIN") == 1 and text.count("MAX31855_LINUX_END") == 1,
          "guest_session_markers")
    check(re.findall(r"^GUEST_EXIT=(-?\d+)$", text, re.M) == ["0"], "guest_exit")
    check(re.findall(r"^MX_COMPLETE$", text, re.M) == ["MX_COMPLETE"], "guest_complete")
    check(not re.search(r"MX_ERROR|FIXTURE_LOAD_FAILED|Kernel panic|BUG:|Oops:", text), "guest_error")
    check(re.findall(r"MX_BINDING spi_id=(\S+) driver=(\S+) mode=(\d+) speed_hz=(\d+)", text) ==
          [("max31855k", "maxim_thermocouple", "0", "156250")], "driver_binding")
    devices = re.findall(r"^MX_DEVICE index=(\d+) name=(\S+)$", text, re.M)
    check(len(devices) == 1 and devices[0][1] == "maxim_thermocouple", "device_identity")
    triggers = re.findall(r"^MX_TRIGGER index=(\d+) name=(\S+)$", text, re.M)
    check(len(triggers) == 1 and triggers[0][1] == "sysfstrig0", "trigger_identity")
    metadata = re.findall(r"^MX_META ([^=\s]+)=(.*)$", text, re.M)
    values = dict(metadata)
    check(len(values) == len(metadata), "duplicate_metadata")
    wanted = {
        "in_temp_scale": "250", "in_temp_ambient_scale": "62.500000",
        "in_temp_thermocouple_type": "K", "buffer0/in_temp_type": "be:s14/16>>2",
        "buffer0/in_temp_index": "0", "buffer0/in_temp_ambient_type": "be:s12/16>>4",
        "buffer0/in_temp_ambient_index": "1", "buffer0/in_timestamp_type": "le:s64/64>>0",
        "buffer0/in_timestamp_index": "2", "buffer0/in_temp_en": "1",
        "buffer0/in_temp_ambient_en": "1", "buffer0/in_timestamp_en": "0",
    }
    for key, value in wanted.items():
        check(values.get(key) == value, "channel_metadata", key=key, expected=value, observed=values.get(key))
    check(re.findall(r"^MX_PHASE (\S+)$", text, re.M) == ["direct", "raw", "generic"], "phase_order")
    direct = re.findall(r"^MX_DIRECT channel=(\S+) errno=(\d+)(?: value=(-?\d+))?$", text, re.M)
    expected_direct = [("temp", "22", ""), ("temp_ambient", "22", "")] if detail else [
        ("temp", "0", str(tc)), ("temp_ambient", "0", str(cj))]
    check(len(direct) == 2 and [item[0] for item in direct] == ["temp", "temp_ambient"], "direct_read_count")
    predict(direct == expected_direct, "direct_result", expected=expected_direct, observed=direct)
    raw_scans = re.findall(r"^MX_RAW index=(\d+) bytes=([0-9a-fA-F]{8})$", text, re.M)
    check(len(raw_scans) == 3 and [item[0] for item in raw_scans] == ["0", "1", "2"], "raw_scan_count")
    predict(raw_scans == [(str(index), raw) for index in range(3)], "raw_scans", observed=raw_scans)
    for index, actual in raw_scans:
        word = int(actual, 16)
        predict((word >> 16) & 1 == bool(detail) and word & 7 == detail,
              "raw_fault_preservation", index=index, word=actual)

    phase, requests, responses = None, [], []
    for line in text.splitlines():
        if line.startswith("MX_PHASE "):
            phase = line.split()[1]
        match = re.fullmatch(r"MX_REQUEST SPI (\d+) (\d+)", line)
        if match:
            requests.append((int(match[1]), int(match[2]), phase))
        match = re.fullmatch(r"MX_RESPONSE DATA (\d+) (-?\d+) ([0-9a-fA-F]{8})", line)
        if match:
            responses.append((int(match[1]), int(match[2]), match[3].lower(), phase))
    phases = ["direct"] * 2 + ["raw"] * 3 + ["generic"] * 3
    check(requests == [(index + 1, 4, mode) for index, mode in enumerate(phases)], "spi_requests")
    check(responses == [(index + 1, 0, raw, mode) for index, mode in enumerate(phases)], "spi_responses")
    check(re.findall(r"^MX_STATE started=(\d+) completed=(\d+) errors=(\d+) busy=(\d+) last_status=(-?\d+)$",
                     text, re.M) == [("8", "8", "0", "0", "0")], "fixture_accounting")
    barrier = re.findall(r"^MX_GENERIC_ENABLE_BARRIER$", text, re.M)
    check(len(barrier) == 1 and "MX_REQUEST SPI 6 4" in text and
          text.index("MX_GENERIC_ENABLE_BARRIER") < text.index("MX_REQUEST SPI 6 4"),
          "generic_enable_barrier")

    blocks = re.findall(r"^MX_GENERIC_BEGIN\n(.*?)^MX_GENERIC_END exit=(-?\d+) signal=(\d+)$",
                        text, re.M | re.S)
    check(len(blocks) == 1, "generic_capture")
    displayed = []
    if len(blocks) == 1:
        content, exit_code, signal = blocks[0]
        check(exit_code == "1" and signal == "0", "generic_exit", exit=exit_code, signal=signal)
        device_id = devices[0][0] if devices else "MISSING"
        trigger_id = triggers[0][0] if triggers else "MISSING"
        expected_setup = [f"iio device number being used is {device_id}",
                          f"iio trigger number being used is {trigger_id}",
                          f"/sys/bus/iio/devices/iio:device{device_id} sysfstrig0"]
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        check(lines[:3] == expected_setup, "generic_setup", observed=lines[:3])
        check(len(lines) == 6, "generic_line_count", observed=len(lines))
        for line in lines[3:]:
            try:
                parts = line.split()
                numbers = [Decimal(part) for part in parts]
                check(len(numbers) == 2 and all(value.is_finite() for value in numbers),
                      "generic_row_format", line=line)
                displayed.append(numbers)
            except InvalidOperation:
                check(False, "generic_unexpected_output", line=line)
        expected_display = [Decimal(tc) * 250, Decimal(cj) * Decimal("62.5")]
        predict(displayed == [expected_display] * 3, "generic_values",
              expected=list(map(str, expected_display)), observed=[[str(value) for value in row] for row in displayed])
    check(re.findall(r"^MX_GENERIC_CLEANUP buffer_enabled=(\d+)$", text, re.M) == ["0"], "generic_cleanup")
    result = checks.result(profile=profile, spi_requests=len(requests), raw_scans=len(raw_scans),
                           displayed_scans=len(displayed), fault_detail=detail,
                           displayed_values=[[str(value) for value in row] for row in displayed])
    result.update(execution_integrity=result["passed"], prediction_matched=not predictions.errors,
                  prediction_errors=predictions.errors)
    result["checks"] += predictions.count
    result["errors"] += predictions.errors
    result["passed"] = not result["errors"]
    return result


def load_pin_auditor(source):
    path = source / "experiments/max31855/audit.py"
    module = types.ModuleType("max31855_captured_pin_audit")
    module.__file__ = str(path)
    # Import machinery may write __pycache__ in the evidence snapshot.
    # Compiling the captured bytes directly keeps verification read-only.
    exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)
    return module


def audit_wire(folder, profile, pin_audit):
    checks = Checks()
    check = checks.check
    raw = PROFILES[profile][0]
    word = int(raw, 16)
    wire = folder / "wire"
    proof, meta, frames = read(wire / "bridge-proof.json"), read(wire / "meta.json"), read(wire / "frames.json")
    transfers = read(folder / "transfers.json")
    check(transfers == [dict(id=index + 1, length=4, received=raw, status=0) for index in range(8)],
          "bridge_transfers")
    check(sha(wire / "sensor.hex") == SENSOR_HEX[profile] and sha(wire / "uart.hex") == UART_HEX,
          "qualified_firmware_identity")
    check(sha(wire / "trace.csv") == proof["trace_sha256"], "trace_hash")
    check(meta["raw_word"] == word and meta["mapping"] == [5, 0, 7, 2] and meta["uart_pin"] == 1 and
          meta["engine"] == 0 and meta["watchdog"] == 64 and meta["phase_ns"] == 13 and
          meta["frame_count"] == 8 and meta["host_writes_during_stimulus"] == 0,
          "wire_contract")
    sensor = pin_audit.audit_run(wire)
    check(sensor["passed"] and sensor == proof["sensor_audit"], "pin_contract_reaudit", details=sensor["errors"][:5])
    trace = pin_audit.Trace(wire / "trace.csv")
    end = meta["stimulus_epoch_ns"] + read(wire / "schedule.json")["duration_ns"]
    uart = pin_audit.decode_uart(trace, 1, end)
    check(uart["passed"] and uart == proof["uart_decoded"], "uart_reaudit")
    with (wire / "samples.csv").open(newline="") as handle:
        samples = list(csv.DictReader(handle))
    check(len(frames) == 8 and len(samples) == 256, "wire_sample_count")
    for index, frame in enumerate(frames):
        check(frame["name"] == "linux_read_" + str(index + 1) and
              len(frame["sample_ns"]) == 32 and frame["bytes_hex"] == raw and frame["observed_word"] == word,
              "wire_frame_identity", frame=index + 1)
        reconstructed = 0
        for offset, time_ns in enumerate(frame["sample_ns"]):
            public = trace.at(time_ns, before=True)
            value = (public["inputs"] >> 5) & 1
            enabled = (public["oe"] >> 5) & 1
            reconstructed = (reconstructed << 1) | value
            position = index * 32 + offset
            wanted = dict(frame=str(index + 1), bit=str(offset), time_ns=str(time_ns),
                          value=str(value), enabled="1")
            check(enabled == 1 and position < len(samples) and samples[position] == wanted,
                  "sample_public_pin_match", frame=index + 1, bit=offset)
        check(reconstructed == word, "wire_reconstructed_word", frame=index + 1, observed=f"{reconstructed:08x}")
    check(proof["passed"] and proof["sample_rpc_match"] and proof["frozen_rtl_unchanged"] and
          proof["raw_frame_count"] == 8 and proof["sampled_bytes_hex"] == [raw] * 8,
          "retained_wire_proof")
    return checks.result(frames=len(frames), sampled_bits=len(samples), uart_frames=uart["frame_count"])


def check_binary_files(root, manifest, observations_only, check):
    expected = {"Image", "config", "iio_generic_buffer", "guest", "kernel_fixture.ko"}
    check(set(manifest) == expected, "binary_set")
    for name in sorted(expected):
        digest = manifest.get(name, "")
        check(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) is not None,
              "binary_hash_format", path=name)
        if observations_only and name != "config":
            continue
        path = root / "binaries" / name
        check(path.is_file() and sha(path) == digest, "binary_hash", path=name)


def audit(root, observations_only=False):
    root = Path(root)
    checks = Checks()
    check = checks.check
    results = []
    try:
        report, manifest = read(root / "report.json"), read(root / "source-manifest.json")
        check(report.get("qualification") is True and report.get("status") == "executed; requires independent result audit",
              "full_execution_required")
        check(report.get("baseline") == BASELINE and report.get("plan_sha256") == PLAN and
              report.get("source_unchanged") is True, "source_execution_binding")
        source = root / "source"
        for name, digest in manifest.items():
            path = source / name
            check(not Path(name).is_absolute() and ".." not in Path(name).parts and
                  path.is_file() and not path.is_symlink() and sha(path) == digest, "source_hash", path=name)
        for name, digest in RTL.items():
            check(manifest.get(name) == digest, "frozen_rtl", path=name)
        check(manifest.get("experiments/max31855_linux/plan.md") == PLAN and
              (source / "experiments/max31855_linux/plan.sha256").read_text().split()[0] == PLAN,
              "frozen_plan")
        check(manifest.get("experiments/max31855/profiles.json") == PROFILE_HASH, "profile_source")
        required = {"experiments/max31855/audit.py", "experiments/max31855/program.py",
                    "tools/protocol_program.py", "tools/hardware_profile.py", "tools/uart_program.py"}
        required |= {"experiments/max31855_linux/" + name for name in
                     ("bridge.py", "bridge_tb.v", "guest.c", "guest_protocol.h", "kernel_fixture.c", "run.py", "build_kernel.py", "audit.py")}
        check(required <= set(manifest), "required_source_snapshot")
        kernel = read(root / "kernel-build.json")
        check(kernel["revision"] == REVISION and kernel["archive_sha256"] == ARCHIVE, "kernel_revision")
        for name, digest in UPSTREAM.items():
            check(kernel["sources"].get(name) == digest and sha(root / "upstream" / name) == digest,
                  "upstream_source", path=name)
        binaries = read(root / "binary-manifest.json")
        check_binary_files(root, binaries, observations_only, check)
        check(all(kernel["binaries"][name] == binaries[name] for name in ("Image", "config", "iio_generic_buffer")) and
              kernel["config_sha256"] == binaries["config"], "kernel_binary_binding")
        config = (root / "binaries/config").read_text()
        for option in ("SPI", "IIO", "IIO_BUFFER", "IIO_TRIGGERED_BUFFER", "IIO_SYSFS_TRIGGER", "MAXIM_THERMOCOUPLE"):
            check(f"CONFIG_{option}=y" in config.splitlines(), "kernel_config", option=option)
        cases = report["cases"]
        check(len(cases) == 8 and {case["profile"] for case in cases} == set(PROFILES), "profile_matrix")
        if checks.errors:
            result = checks.result(cases=results, scope="Source/binary prerequisite failed; pin auditor was not executed")
            result.update(execution_integrity=False, prediction_matched=False, prediction_errors=[])
            return result
        pin_audit = load_pin_auditor(source)
        for case in cases:
            profile = case["profile"]
            folder = root / profile
            execution = read(folder / "execution.json")
            check(sha(folder / "execution.json") == case["execution_sha256"] and case["transfers"] == 8,
                  "execution_receipt", profile=profile)
            check(execution["error"] is None and execution["qemu_exit"] == 0 and
                  execution["profile"]["name"] == profile and execution["profile"]["raw_word"] == PROFILES[profile][0],
                  "execution_status", profile=profile)
            for key, filename in (("kernel_sha256", "Image"), ("fixture_sha256", "kernel_fixture.ko"),
                                  ("guest_sha256", "guest"), ("utility_sha256", "iio_generic_buffer")):
                check(execution[key] == binaries[filename], "case_binary_binding", profile=profile, binary=filename)
            if observations_only:
                check(re.fullmatch(r"[0-9a-f]{64}", execution["initramfs_sha256"]) is not None,
                      "recorded_initramfs_hash", profile=profile)
            else:
                check(sha(folder / "initramfs.cpio.gz") == execution["initramfs_sha256"], "initramfs_hash", profile=profile)
            console = audit_console((folder / "console.log").read_text(), profile)
            wire = audit_wire(folder, profile, pin_audit)
            check(console["execution_integrity"], "linux_observations", profile=profile,
                  details=[error for error in console["errors"] if error not in console["prediction_errors"]])
            check(wire["passed"], "wire_observations", profile=profile, details=wire["errors"])
            check(execution["bridge_proof"] == read(folder / "wire/bridge-proof.json"), "bridge_receipt_binding", profile=profile)
            results.append(dict(profile=profile, console=console, wire=wire,
                                console_sha256=sha(folder / "console.log")))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        check(False, "input_error", detail=str(error))
    result = checks.result(cases=results, profile_count=len(results), spi_reads=sum(case["console"]["metrics"]["spi_requests"] for case in results),
                         scope="Pinned Linux driver and example utility; raw buffer retains fault bits, converted display omits them if predicted",
                         limits=["RTL time freezes between SPI requests; not real-controller or wall-clock timing",
                                 "Constant preloaded profiles; no analog, SDF, electrical or silicon measurement",
                                 "Source-predicted acquisition behavior, not a new Linux bug or superiority claim"])
    prediction_errors = [dict(profile=case["profile"], **error) for case in results for error in case["console"]["prediction_errors"]]
    result.update(execution_integrity=result["passed"], prediction_matched=len(results) == 8 and not prediction_errors,
                  prediction_errors=prediction_errors,
                  verification_mode="saved_observations" if observations_only else "full_local_artifacts",
                  binary_bytes_verified=not observations_only)
    if observations_only:
        result["metrics"]["limits"].append("Executable and initramfs bytes omitted; recorded binary hashes checked for consistency only")
    result["errors"] += prediction_errors
    result["passed"] = result["execution_integrity"] and result["prediction_matched"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--observations-only", action="store_true",
                        help="verify retained source, config, traces and logs; no executable/initramfs byte claim")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose a new receipt path; earlier observations are preserved")
    result = audit(args.input, args.observations_only)
    result["auditor_sha256"] = sha(__file__)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(dict(passed=result["passed"], output=str(args.output), errors=result["errors"])))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
