#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Retain a bounded JTAG controller experiment on unchanged flex-v3 RTL."""
import argparse
import hashlib
import importlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
BASELINE = "39baefd6d366a2acd9d109141b951e8599530738"
BASELINE_HASHES = {
    "src/flex_core.v": "8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4",
    "src/flex_loader.v": "0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325",
    "src/flex_top.v": "6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46",
}
SOURCES = list(BASELINE_HASHES) + [
    "LICENSE", "NOTICE", "tools/protocol_program.py", "tools/hardware_profile.py",
    "tools/uart_program.py", "experiments/jtag_flex/plan.json",
    "experiments/jtag_flex/plan.sha256", "experiments/jtag_flex/program.py",
    "experiments/jtag_flex/tap.v", "experiments/jtag_flex/testbench.v",
    "experiments/jtag_flex/audit.py", "experiments/jtag_flex/run.py",
    "experiments/jtag_flex/README.md", "experiments/jtag_flex/check_evidence.py",
]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def invoke(command, folder, name):
    command = list(map(str, command))
    result = subprocess.run(command, cwd=folder, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, timeout=60)
    log = folder / (name + ".log")
    log.write_text(result.stdout)
    record = dict(command=command, returncode=result.returncode, log_sha256=sha(log))
    write(folder / (name + ".json"), record)
    if result.returncode:
        raise RuntimeError("command failed: " + str(log))
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iverilog", default=shutil.which("iverilog"))
    parser.add_argument("--vvp", default=shutil.which("vvp"))
    args = parser.parse_args()
    if not args.iverilog or not args.vvp:
        parser.error("supply local --iverilog and --vvp paths")
    output = args.output.resolve()
    if output.exists():
        parser.error("output exists; choose a new path to retain old evidence")
    output.mkdir(parents=True)
    report = dict(schema="jtag-flex-result-v1", status="running", baseline=BASELINE,
                  positive_cases=[], negative_controls=[])
    try:
        expected_plan = (ROOT / "experiments/jtag_flex/plan.sha256").read_text().strip()
        assert expected_plan == sha(ROOT / "experiments/jtag_flex/plan.json"), "plan digest differs"
        source = output / "source"
        for relative in SOURCES:
            target = source / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, target)
        manifest = {name: sha(source / name) for name in SOURCES}
        assert all(manifest[name] == digest for name, digest in BASELINE_HASHES.items()), "baseline RTL changed"
        write(output / "source-manifest.json", manifest)
        report.update(source_manifest_sha256=sha(output / "source-manifest.json"),
                      source_sha256=manifest, plan_sha256=expected_plan)
        tool_hashes = {}
        for executable in (Path(args.iverilog), Path(args.vvp), Path(sys.executable)):
            tool_hashes[str(executable.resolve())] = sha(executable.resolve())
            native = executable.parent.parent / "libexec" / executable.name
            if native.exists():
                tool_hashes[str(native.resolve())] = sha(native.resolve())
        report["tool_sha256"] = tool_hashes
        invoke([args.iverilog, "-V"], output, "iverilog-version")
        invoke([args.vvp, "-V"], output, "vvp-version")
        sys.path.insert(0, str(source))
        generator = importlib.import_module("experiments.jtag_flex.program")
        audit = importlib.import_module("experiments.jtag_flex.audit").audit
        uart_generator = importlib.import_module("tools.uart_program").uart_program
        candidate = generator.program()
        wrong_pin = generator.program(sample_pin=2)
        uart = uart_generator(b"JG", 64, "flex-v3")
        uart[-1] = 0x3001
        programs = dict(jtag=candidate.words, wrong_sample_pin=wrong_pin.words, uart=uart)
        report["programs"] = {}
        for name, words in programs.items():
            assert len(words) <= 128
            path = output / (name + ".hex")
            path.write_text("".join(f"{w:04x}\n" for w in words))
            report["programs"][name] = dict(words=len(words), sha256=sha(path))
        report["entry_points"] = candidate.labels
        compiler = [args.iverilog, "-g2012", "-s", "jtag_flex_tb", "-o", output / "test.vvp"]
        compiler += [source / p for p in list(BASELINE_HASHES) + ["experiments/jtag_flex/tap.v", "experiments/jtag_flex/testbench.v"]]
        report["compile"] = invoke(compiler, output, "compile")
        plan = json.loads((source / "experiments/jtag_flex/plan.json").read_text())

        def case(name, engine, pattern, image="jtag", corrupt=0, bad_path=0):
            folder = output / name
            folder.mkdir()
            command = [args.vvp, output / "test.vvp", f"+OUT={folder}",
                       f"+PROGRAM={output / (image + '.hex')}", f"+UART={output / 'uart.hex'}",
                       f"+ENGINE={engine}", f"+WORDS={len(programs[image])}",
                       f"+UART_WORDS={len(uart)}", f"+TMS_PC={candidate.labels['tms']}",
                       f"+DATA_PC={candidate.labels['data']}", f"+LAST_PC={candidate.labels['last']}",
                       f"+IDCODE={pattern['idcode']}", f"+BYPASS={pattern['bypass_tx']}",
                       f"+CORRUPT={corrupt}", f"+BAD_PATH={bad_path}"]
            simulation = invoke(command, folder, "simulation")
            result = audit(folder, engine, int(pattern["idcode"], 16), int(pattern["bypass_tx"], 16))
            write(folder / "audit.json", result)
            return dict(name=name, engine=engine, pattern=pattern, simulation=simulation,
                        audit=result, pins_sha256=sha(folder / "pins.csv"),
                        readback_sha256=sha(folder / "readback.csv"))

        for engine in (0, 1):
            for index, pattern in enumerate(plan["cases"]):
                record = case(f"engine-{engine}-pattern-{index}", engine, pattern)
                report["positive_cases"].append(record)
                write(output / "result.json", report)
                assert record["audit"]["status"] == "passed", record["audit"]["errors"]
        for name, options, expected in [
            ("wrong-tdo", dict(corrupt=1), "IDCODE pin bits differ"),
            ("wrong-tap-path", dict(bad_path=1), "incorrect IR/DR scan sequence or lengths"),
            ("wrong-sample-pin", dict(image="wrong_sample_pin"), "IDCODE host readback differs"),
        ]:
            record = case(name, 0, plan["cases"][0], **options)
            record["required_error"] = expected
            report["negative_controls"].append(record)
            write(output / "result.json", report)
            assert record["audit"]["status"] == "failed" and expected in record["audit"]["errors"], "negative control was not detected"
        report["status"] = "passed"
    except Exception as error:
        report["status"] = "failed"
        report["error"] = str(error)
        raise
    finally:
        write(output / "result.json", report)
    print(json.dumps(dict(status=report["status"], output=str(output),
                         program_words=report["programs"]["jtag"]["words"],
                         positive_cases=len(report["positive_cases"]),
                         detected_controls=len(report["negative_controls"]))))


if __name__ == "__main__":
    main()
