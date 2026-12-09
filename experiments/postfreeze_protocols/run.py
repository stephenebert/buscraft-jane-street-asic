#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run predeclared post-freeze output programs through the public loader.

Raw traces, sources, images, logs and unsuccessful attempts remain in a fresh
output directory. Functional gates have no SDF or physical-pad model.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from experiments.postfreeze_protocols.verify import FIXED_SOURCES

PLAN_COMMIT = "cfba5131ab1ed2e256ec34855a9d95e526f2e9e0"
AMENDMENT_COMMIT = "7fea3533241efc4978b62ee3bb540e08f1dd6f65"
AMENDMENT_PATH = "docs/postfreeze-simulator-amendment.md"
ADAPTER_PATH = "experiments/postfreeze_protocols/simulation_adapter.sv"
HARDWARE_COMMIT = "7618e9259abf21a20e74d1504e342b2a3f5e75df"
PLAN_PATH = "docs/postfreeze-protocol-plan.md"
RTL = ("src/flex_top.v", "src/flex_core.v", "src/flex_loader.v")
MODELS = {name.removeprefix("gates/"): expected for name, expected in FIXED_SOURCES.items()
          if name.startswith("gates/")}
NATIVE = ROOT.parent / "protocol-emulator-asic/build/tools/oss-cad-suite/bin"
DEFAULT_GATES = ROOT / ("build/i2c-uart-supplement-package/extraction.RXpOimX2/"
                       "buscraft-8x4-i2c-uart-supplement/sources/gates")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sha(path):
    return digest(Path(path).read_bytes())


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def verify_frozen_source(name, actual, ref):
    if actual != FIXED_SOURCES[name]:
        raise ValueError(f"Frozen source hash differs: {name}")
    git = shutil.which("git")
    if not git:
        return "sha256"
    env = {**os.environ, "GIT_NO_LAZY_FETCH": "1"}
    exists = subprocess.run([git, "cat-file", "-e", ref + "^{commit}"], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if exists.returncode:
        return "sha256"
    committed = subprocess.check_output([git, "show", ref + ":" + name], cwd=ROOT, env=env)
    if digest(committed) != actual:
        raise ValueError(f"Frozen source differs from {ref}: {name}")
    return "git-and-sha256"


def ps2_cases():
    sequence = (0x00, 0xff, 0x55, 0xaa, 0x1c, 0xf0, 0x1c, 0xe0, 0x14, 0xe0, 0xf0, 0x14)
    cases = [dict(name=f"good-{i:02d}-{value:02x}", byte=value, kind="good", params={})
             for i, value in enumerate(sequence)]
    cases += [
        dict(name="parity-error", byte=0x55, kind="bad", defect="parity", params={"parity_error": True}),
        dict(name="bad-stop", byte=0x55, kind="bad", defect="stop", params={"bad_stop": True}),
        dict(name="fast-clock", byte=0x55, kind="bad", defect="timing", params={"half_period": 800}),
        dict(name="preframe-inhibit", byte=0x55, kind="good", params={}, preinhibit_us=200),
        dict(name="midframe-inhibit", byte=0x55, kind="limitation", params={}, midinhibit_us=2000),
    ]
    return cases


def wiegand_cases():
    vectors = ((0, 0), (0, 1), (128, 0), (170, 31527), (255, 65535), (170, 21845))
    cases = [dict(name=f"good-{facility:02x}-{credential_id:05d}", facility=facility,
                  credential_id=credential_id, kind="good", params={})
             for facility, credential_id in vectors]
    controls = (("leading-parity-error", "leading_parity", {"leading_error": True}),
                ("trailing-parity-error", "trailing_parity", {"trailing_error": True}),
                ("truncated-frame", "pulse_count", {"truncate": True}),
                ("simultaneous-lines", "simultaneous_low", {"simultaneous": True}),
                ("short-pulse", "pulse_width_timing", {"pulse_clocks": 200}))
    cases += [dict(name=name, facility=170, credential_id=31527, kind="bad", defect=defect, params=params)
              for name, defect, params in controls]
    return cases


def copy_inputs(out, args):
    snapshots = out / "sources"
    snapshots.mkdir()
    bound = {}
    verification = {}
    references = {**dict.fromkeys(RTL, HARDWARE_COMMIT), PLAN_PATH: PLAN_COMMIT,
                  AMENDMENT_PATH: AMENDMENT_COMMIT}
    names = [*RTL, PLAN_PATH, AMENDMENT_PATH, ADAPTER_PATH,
             "tools/protocol_program.py", "tools/hardware_profile.py",
             "tools/ps2_program.py", "tools/wiegand_program.py", "experiments/hx711_timing/loader_tasks.vh",
             "experiments/postfreeze_protocols/bench.v", "experiments/postfreeze_protocols/run.py",
             "experiments/postfreeze_protocols/decode.py", "experiments/postfreeze_protocols/verify.py"]
    for name in names:
        src, dst = ROOT / name, snapshots / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        bound[name] = sha(dst)
        if name in references:
            verification[name] = verify_frozen_source(name, bound[name], references[name])
    for name, expected in MODELS.items():
        src = args.gates / name
        dst = snapshots / "gates" / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        actual = sha(dst)
        if actual != expected:
            raise ValueError("Gate input hash differs: " + str(src))
        bound["gates/" + name] = actual
    save(out / "source-hashes.json", bound)
    return bound, verification


def tool_record(path):
    path = Path(path).resolve()
    record = {"path": str(path), "sha256": sha(path)}
    executable = path.parent.parent / "libexec" / path.name
    if executable.is_file():
        record["wrapped_executable"] = str(executable)
        record["wrapped_executable_sha256"] = sha(executable)
    result = subprocess.run([str(path), "-V"], capture_output=True, text=True, timeout=15)
    record.update(version_returncode=result.returncode,
                  version=(result.stdout + result.stderr).strip())
    return record


def compile_model(out, args, model):
    sources = out / "sources"
    binary = out / (model + (".vvp" if args.simulator == "icarus" else ".native"))
    closure = [*RTL, "experiments/hx711_timing/loader_tasks.vh", "experiments/postfreeze_protocols/bench.v"]
    if model == "gates":
        closure = ["gates/" + name for name in MODELS] + closure[-2:]
        if args.simulator == "verilator":
            closure += [ADAPTER_PATH]
    if args.reuse_build:
        previous = args.reuse_build.resolve()
        identity = json.loads((previous / "result.json").read_text())
        if identity.get("simulator") != args.simulator:
            raise ValueError("Reused build uses another simulator")
        for name in closure:
            if sha(previous / "sources" / name) != sha(sources / name):
                raise ValueError("Reused compile input differs: " + name)
        receipt = json.loads((previous / (model + "-compile.json")).read_text())
        if receipt.get("returncode") != 0 or sha(previous / binary.name) != receipt["binary_sha256"]:
            raise ValueError("Reused simulator binary differs")
        tool = "verilator" if args.simulator == "verilator" else "iverilog"
        if sha(getattr(args, tool)) != identity["tools"][tool]["sha256"]:
            raise ValueError("Reused compiler identity differs")
        shutil.copy2(previous / binary.name, binary)
        save(out / (model + "-compile.json"), {"returncode": 0, "binary_sha256": sha(binary),
             "reused_from": str(previous), "origin_compile_receipt_sha256": sha(previous / (model + "-compile.json")),
             "origin_receipt": receipt, "verified_input_closure": {name: sha(sources / name) for name in closure}})
        return binary
    if args.simulator == "icarus":
        command = [str(args.iverilog), "-g2012", "-s", "postfreeze_protocol_tb",
                   "-I", str(sources / "experiments/hx711_timing"), "-o", str(binary)]
    else:
        command = [str(args.verilator), "--binary", "--timing", "--top-module", "postfreeze_protocol_tb",
                   "-Wno-fatal", "-j", "2", "--Mdir", str(out / (model + "-obj")),
                   "-I" + str(sources / "experiments/hx711_timing"), "-o", str(binary)]
    if model == "gates":
        command += ["-DFUNCTIONAL", "-DSIM"]
        command += [str(sources / "gates" / name) for name in MODELS]
        if args.simulator == "verilator":
            command += [str(sources / ADAPTER_PATH)]
    else:
        command += [str(sources / name) for name in RTL]
    command += [str(sources / "experiments/postfreeze_protocols/bench.v")]
    with (out / (model + "-compile.log")).open("x") as log:
        result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                                cwd=out, timeout=600)
    record = {"command": command, "returncode": result.returncode}
    if result.returncode == 0:
        record["binary_sha256"] = sha(binary)
    save(out / (model + "-compile.json"), record)
    if result.returncode:
        raise RuntimeError(model + " compilation failed")
    return binary


def timeline(path):
    with Path(path).open() as source:
        rows = [{k: int(v) for k, v in r.items()} for r in csv.DictReader(source)]
    # The first baseline row is before ARM; compare all public pin changes.
    return [tuple(r[k] for k in ("time_ps", "external", "out", "oe", "pins", "active", "done")) for r in rows]


def decoded_byte(decoded):
    for key in ("byte", "decoded_byte", "value"):
        if key in decoded:
            return decoded[key]
    frames = decoded.get("frames", [])
    if len(frames) == 1:
        for key in ("byte", "decoded_byte", "value"):
            if key in frames[0]:
                return frames[0][key]
    return None


def run_case(out, args, case, engine, model):
    from experiments.postfreeze_protocols.decode import decode_ps2, decode_wiegand
    directory = out / "cases" / f"{case['name']}-engine{engine}-{model}"
    directory.mkdir(parents=True)
    trace = directory / "pins.csv"
    command = ([str(args.vvp), str(out / (model + ".vvp"))] if args.simulator == "icarus"
               else [str(out / (model + ".native"))])
    command += ["+IMAGE=" + str(out / "images" / (case["name"] + ".hex")),
               "+TRACE=" + str(trace), f"+ENGINE={engine}", f"+WORDS={case['word_count']}",
               f"+PREINHIBIT_US={case.get('preinhibit_us', 0)}",
               f"+MIDINHIBIT_US={case.get('midinhibit_us', 0)}",
               f"+HORIZON_US={53000 if args.protocol == 'wiegand' else 3500 if case.get('midinhibit_us') else 1400 if case.get('preinhibit_us') else 1200}"]
    record = {"protocol": args.protocol, "case": case["name"], "kind": case["kind"],
              "engine": engine, "model": model, "simulator": args.simulator, "command": command,
              "word_count": case["word_count"], "image_sha256": case["image_sha256"],
              "status": "running"}
    record["expected"] = ({"byte": case["byte"]} if args.protocol == "ps2" else
                          {"facility": case["facility"], "credential_id": case["credential_id"]})
    if model == "gates" and args.simulator == "verilator":
        record["functional_adapter"] = args.functional_adapter
    if case.get("defect"):
        record["defect"] = case["defect"]
    started = time.monotonic()
    try:
        with (directory / "simulation.log").open("x") as log:
            result = subprocess.run(command, cwd=directory, stdout=log, stderr=subprocess.STDOUT,
                                    timeout=args.timeout)
        record["returncode"] = result.returncode
        if result.returncode:
            raise RuntimeError("simulation returned " + str(result.returncode))
        final = re.search(r"FINAL .* uo=(\d+) running=(\d+) paused_or_done=(\d+) fault=(\d+)",
                          (directory / "simulation.log").read_text())
        if not final:
            raise RuntimeError("Missing final public status")
        record["public_final_status"] = dict(zip(("uo", "running", "paused_or_done", "fault"),
                                                map(int, final.groups())))
        decoded = (decode_ps2 if args.protocol == "ps2" else decode_wiegand)(trace)
        save(directory / "decoded.json", decoded)
        record.update(trace_sha256=sha(trace), decoded=decoded)
        errors = decoded.get("errors")
        if not isinstance(errors, list):
            raise RuntimeError("Decoder did not provide errors list")
        if final.group(4) != "0":
            raise RuntimeError("DUT public fault asserted")
        if not int(final.group(3)):
            raise RuntimeError("Program not publicly paused/done by horizon")
        if not decoded.get("final_released") or not decoded.get("final_idle"):
            raise RuntimeError("Output lines did not finish released and idle")
        forbidden = [error for error in errors if error.startswith(("capture_", "final_")) or error in
                     ("pin_resolution", "driven_high", "other_driven", "empty_capture", "active_segments")]
        if forbidden:
            raise RuntimeError("Capture or electrical-contract failure: " + repr(forbidden))
        if case["kind"] == "good":
            if errors:
                raise RuntimeError("Good frame rejected: " + repr(errors))
            if args.protocol == "ps2":
                actual = decoded_byte(decoded)
                if actual != case["byte"]:
                    raise RuntimeError(f"Decoded byte {actual!r} differs from expected {case['byte']}")
            else:
                actual = (decoded.get("facility"), decoded.get("credential_id"))
                if actual != (case["facility"], case["credential_id"]):
                    raise RuntimeError("Decoded credential differs: " + repr(actual))
            record["status"] = "passed"
        elif case["kind"] == "bad":
            terms = {"parity": ("parity",), "stop": ("stop",),
                     "timing": ("clock", "half", "timing", "period")}.get(case["defect"], (case["defect"],))
            text = json.dumps(errors).lower()
            if not errors or not any(term in text for term in terms):
                raise RuntimeError("Bad frame not rejected for intended defect: " + repr(errors))
            record["status"] = "passed"
            record["intended_rejection"] = case["defect"]
        else:
            record["status"] = "observed-limitation"
            record["limitation"] = "Mid-frame host inhibition has no abort/retry support; raw outcome retained."
    except Exception as error:
        record.update(status="failed", error=repr(error))
    if trace.is_file():
        record["trace_sha256"] = sha(trace)
    if (directory / "simulation.log").is_file():
        record["simulation_log_sha256"] = sha(directory / "simulation.log")
    record["wall_seconds"] = round(time.monotonic() - started, 3)
    save(directory / "result.json", record)
    print(f"{record['status']}: {case['name']} engine{engine} {model} ({record['wall_seconds']}s)", flush=True)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--protocol", choices=("ps2", "wiegand"), default="ps2")
    parser.add_argument("--gates", type=Path, default=DEFAULT_GATES)
    parser.add_argument("--iverilog", type=Path, default=NATIVE / "iverilog")
    parser.add_argument("--vvp", type=Path, default=NATIVE / "vvp")
    parser.add_argument("--simulator", choices=("icarus", "verilator"), default="icarus")
    parser.add_argument("--verilator", type=Path, default=NATIVE / "verilator")
    parser.add_argument("--reuse-build", type=Path, help="Reuse binaries only after checking their complete compile-input closure")
    parser.add_argument("--compatibility", type=Path, default=ROOT / "build/postfreeze-protocol-cell-compatibility-20261124-03")
    parser.add_argument("--icarus-crosscheck", type=Path, default=ROOT / "build/postfreeze-protocols-20261124/attempt-04")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--case", action="append", help="Optional explicit smoke selection; omitted runs all declared cases")
    parser.add_argument("--model", action="append", choices=("rtl", "gates"))
    args = parser.parse_args()
    if not 1 <= args.workers <= 4:
        parser.error("workers must be 1..4")
    args.output = args.output.resolve()
    args.gates = args.gates.resolve()
    args.iverilog, args.vvp = args.iverilog.resolve(), args.vvp.resolve()
    args.verilator = args.verilator.resolve()
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    report = {"status": "preparing", "hardware_commit": HARDWARE_COMMIT,
              "official_run": 45102735164, "plan_commit": PLAN_COMMIT,
              "protocol": args.protocol, "simulator": args.simulator, "clock_hz": 40_000_000,
              "gate_mode": "Functional standard cells, no SDF or physical pad models",
              "selection": {"case": args.case, "models": args.model or ["rtl", "gates"]}}
    try:
        bound, verification = copy_inputs(out, args)
        report["plan_sha256"] = bound[PLAN_PATH]
        report["source_hashes"] = bound
        report["source_verification"] = verification
        report["amendment_commit"] = AMENDMENT_COMMIT
        report["amendment_sha256"] = bound[AMENDMENT_PATH]
        args.functional_adapter = None
        if args.simulator == "verilator" and "gates" in report["selection"]["models"]:
            compatibility_file = args.compatibility.resolve() / "result.json"
            compatibility = json.loads(compatibility_file.read_text())
            if compatibility.get("status") != "passed" or compatibility["source_hashes"][ADAPTER_PATH] != bound[ADAPTER_PATH]:
                raise ValueError("Simulator adapter has no matching passed cell compatibility check")
            shutil.copyfile(compatibility_file, out / "compatibility-result.json")
            args.functional_adapter = {"path": ADAPTER_PATH, "sha256": bound[ADAPTER_PATH],
                                       "amendment_commit": AMENDMENT_COMMIT,
                                       "amendment_sha256": bound[AMENDMENT_PATH],
                                       "compatibility_receipt_sha256": sha(compatibility_file)}
            report["functional_adapter"] = args.functional_adapter
        report["tools"] = {"iverilog": tool_record(args.iverilog), "vvp": tool_record(args.vvp),
                           "python": {"executable": sys.executable, "version": sys.version,
                                      "sha256": sha(sys.executable)}}
        if args.simulator == "verilator":
            report["tools"]["verilator"] = tool_record(args.verilator)
        from tools.ps2_program import ps2_device_program
        from tools.wiegand_program import wiegand26_program
        cases = ps2_cases() if args.protocol == "ps2" else wiegand_cases()
        if args.case:
            selected = set(args.case)
            if selected - {case["name"] for case in cases}:
                raise ValueError("Unknown case selection")
            cases = [case for case in cases if case["name"] in selected]
        (out / "images").mkdir()
        for case in cases:
            program = (ps2_device_program(case["byte"], **case["params"]) if args.protocol == "ps2" else
                       wiegand26_program(case["facility"], case["credential_id"], **case["params"]))
            words = program.words
            image = out / "images" / (case["name"] + ".hex")
            image.write_text("".join(f"{word:04x}\n" for word in words))
            case.update(word_count=len(words), image_sha256=sha(image), words=words,
                        labels=program.labels)
        report["cases"] = cases
        save(out / "declaration.json", report)
        for model in report["selection"]["models"]:
            compile_model(out, args, model)
        report["status"] = "running"
        save(out / "result.json", report)
        results = []
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            jobs = [pool.submit(run_case, out, args, case, engine, model)
                    for case in cases for engine in (0, 1) for model in report["selection"]["models"]]
            for job in as_completed(jobs):
                results.append(job.result())
                report["results"] = sorted(results, key=lambda r: (r["case"], r["engine"], r["model"]))
                save(out / "result.json", report)
        comparisons = []
        if set(report["selection"]["models"]) == {"rtl", "gates"}:
            for case in cases:
                for engine in (0, 1):
                    paths = [out / "cases" / f"{case['name']}-engine{engine}-{model}" / "pins.csv"
                             for model in ("rtl", "gates")]
                    try:
                        traces = [timeline(path) for path in paths]
                        equal = traces[0] == traces[1]
                        first = next((i for i, (a, b) in enumerate(zip(*traces)) if a != b), None)
                        comparisons.append({"case": case["name"], "engine": engine,
                                            "exact_rows_equal": equal,
                                            "rows": list(map(len, traces)), "first_different_row": first})
                    except Exception as error:
                        comparisons.append({"case": case["name"], "engine": engine, "error": repr(error)})
        report["rtl_gate_comparisons"] = comparisons
        if args.protocol == "ps2" and args.simulator == "verilator" and any(case["name"] == "good-00-00" for case in cases):
            cross = args.icarus_crosscheck.resolve()
            original = json.loads((cross / "result.json").read_text())
            if original.get("status") != "passed" or original.get("simulator") != "icarus":
                raise ValueError("Original Icarus full-frame crosscheck is not passed")
            crosschecks = []
            for engine in (0, 1):
                relative = f"cases/good-00-00-engine{engine}-gates/pins.csv"
                same = timeline(out / relative) == timeline(cross / relative)
                crosschecks.append({"engine": engine, "exact_rows_equal": same,
                                    "original_trace_sha256": sha(cross / relative),
                                    "adapted_trace_sha256": sha(out / relative)})
            report["original_icarus_crosscheck"] = {"path": str(cross), "receipt_sha256": sha(cross / "result.json"),
                                                    "comparisons": crosschecks}
            if not all(check["exact_rows_equal"] for check in crosschecks):
                raise RuntimeError("Adapted Verilator pin trace differs from original Icarus gates")
        failures = [r for r in results if r["status"] == "failed"]
        mismatch = [r for r in comparisons if not r.get("exact_rows_equal", False)]
        report.update(status="failed" if failures or mismatch else "passed",
                      counts={"runs": len(results), "passed": sum(r["status"] == "passed" for r in results),
                              "limitations": sum(r["status"] == "observed-limitation" for r in results),
                              "failed": len(failures), "rtl_gate_mismatches": len(mismatch)})
        for name, expected in bound.items():
            if sha(out / "sources" / name) != expected:
                raise RuntimeError("Snapshot changed during execution: " + name)
            if not name.startswith("gates/") and sha(ROOT / name) != expected:
                raise RuntimeError("Live source changed during execution: " + name)
        report["live_sources_unchanged"] = True
    except Exception as error:
        report.update(status="failed", error=repr(error))
    save(out / "result.json", report)
    print(json.dumps({k: report.get(k) for k in ("status", "counts", "error")}), flush=True)
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
