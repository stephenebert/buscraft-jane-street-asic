#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compile and independently qualify a recipe inside an existing local runtime.

This module launches only the pinned simulator tools, never Docker. The same
``qualify`` API is available to ordinary scripts and the packaged command.
No prior reports or simulator results are read.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.robust_trigger.run import make_bench, program_hash
from experiments.recipe_preflight.stimulus import generate
from tools.hardware_profile import LEGACY, FLEX, PROFILES, profile

ROW_FIELDS = ("t_ps", "sda", "scl", "event", "irq_n", "stimulus_drive", "output_mask",
              "output_value", "ui_in", "uio_in", "uo_out", "uio_out", "uio_oe",
              "rst_n", "ena", "host")
INPUTS = (
    "experiments/recipe_preflight/plan.json",
    "experiments/recipe_preflight/runner.py",
    "experiments/recipe_preflight/stimulus.py",
    "experiments/recipe_preflight/audit.py",
    "experiments/transaction_lifetime/program.py",
    "experiments/robust_trigger/program.py",
    "experiments/robust_trigger/run.py",
    "experiments/robust_trigger/stimulus.py",
    "experiments/robust_trigger/audit.py",
    "tools/hardware_profile.py", "experiments/recipe_preflight/flex_bench.py",
    "experiments/recipe_preflight/routing_bench.py", "src/flex_top.v", "src/flex_loader.v", "src/flex_core.v",
    "experiments/flexibility/rtl/flex_top.v", "experiments/flexibility/rtl/flex_loader.v",
    "experiments/flexibility/rtl/flex_core.v",
    "tools/protocol_program.py", "src/project.v", "src/programmable_output.v", "LICENSE",
)
PRODUCTION = {
    "src/project.v": "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c",
    "src/programmable_output.v": "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a",
    "experiments/transaction_lifetime/program.py": "44afae9333b29252052ca53b70657fc6bf75f0590a18265cf82bba3f61d39bee",
}
IVERILOG = "/opt/oss-cad-suite/bin/iverilog"
VVP = "/opt/oss-cad-suite/bin/vvp"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def normalize_recipe(value):
    """Accept only the four public recipe fields, without implicit conversion."""
    fields = dict(address=(8, 119), pointer=(0, 255), data_byte=(0, 1), fall_in_byte=(1, 8))
    if type(value) is not dict or set(value) != set(fields):
        raise ValueError("Recipe must contain exactly address, pointer, data_byte and fall_in_byte")
    for field, (low, high) in fields.items():
        if type(value[field]) is not int or not low <= value[field] <= high:
            raise ValueError(f"{field} must be an integer from {low} through {high}")
    return dict(value, id="user", output_pin=2, output_level=1)


def read_hex(path, hardware_profile=LEGACY):
    """Accept one through 64 complete four-digit hexadecimal instruction lines."""
    return parse_hex(Path(path).read_bytes(), hardware_profile)


def parse_hex(data, hardware_profile=LEGACY):
    """Parse captured bytes so the recorded input and executed words agree."""
    capacity = profile(hardware_profile)["program_words"]
    lines = data.decode("ascii").splitlines()
    if not 1 <= len(lines) <= capacity or any(re.fullmatch(r"[0-9a-fA-F]{4}", line) is None for line in lines):
        raise ValueError(f"Candidate HEX must contain 1..{capacity} lines of exactly four hex digits")
    return [int(line, 16) for line in lines]


def snapshot(output):
    hashes = {}
    for name in INPUTS:
        source, target = ROOT / name, output / "source" / name
        if not source.is_file() or source.is_symlink():
            raise ValueError("Missing or nonregular source input: " + name)
        checksum = sha(source)
        if name in PRODUCTION and checksum != PRODUCTION[name]:
            raise ValueError("Frozen production/compiler input changed: " + name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        hashes[name] = checksum
    save(output / "source-manifest.json", hashes)
    return hashes


def unchanged(hashes, output):
    return all(sha(ROOT / name) == checksum == sha(output / "source" / name)
               for name, checksum in hashes.items())


def compile_recipe(recipe, output):
    code = ("import json,sys;sys.path.insert(0,sys.argv[1]);"
            "from experiments.transaction_lifetime.program import firmware;"
            "print(json.dumps(firmware(json.loads(sys.argv[2])).words))")
    command = [sys.executable, "-B", "-I", "-c", code, str(output / "source"), json.dumps(recipe)]
    save(output / "compiler-command.json", command)
    process = subprocess.run(command, capture_output=True, text=True, timeout=60,
                             cwd=output / "source")
    (output / "compiler.log").write_text(process.stdout + process.stderr)
    if process.returncode:
        raise RuntimeError("Compiler failed; inspect compiler.log")
    words = json.loads(process.stdout)
    if type(words) is not list or not 1 <= len(words) <= 64 or any(type(w) is not int or not 0 <= w <= 65535 for w in words):
        raise RuntimeError("Compiler returned an invalid instruction image")
    return words


def qualify(recipe, output, candidate=None, hardware_profile=LEGACY, engine=0, pin_mapping=None, writable_mask=None):
    """Run the complete preflight and return its independent audit report.

``recipe`` is a dict with the four public fields. ``candidate`` is an optional
HEX path to test instead of compiling. Both accepted and rejected simulations
are retained in a new output directory. A rejection returns a normal report;
invalid inputs and infrastructure problems raise instead of being called passes.
    """
    selected = profile(hardware_profile, engine, pin_mapping=pin_mapping, writable_mask=writable_mask)
    routing = {}
    if hardware_profile == "flex-v3":
        routing = dict(pin_mapping=list(selected["pin_mapping"]), writable_mask=selected["writable_mask"])
        if len(set(routing["pin_mapping"])) != 4 or not routing["writable_mask"] & 4:
            raise ValueError("Recipe requires four distinct physical pins and writable logical event P2")
    recipe = normalize_recipe(recipe)
    external_bytes = Path(candidate).read_bytes() if candidate is not None else None
    external_words = parse_hex(external_bytes, hardware_profile) if candidate is not None else None
    output = Path(output).resolve()
    if any(char in str(output) for char in ('"', "\n", "\r", "\\")):
        raise ValueError("Output path cannot contain Verilog string escape characters")
    output.mkdir(parents=True, exist_ok=False)
    try:
        save(output / "recipe.json", recipe)
        save(output / "hardware.json", dict(hardware_profile=hardware_profile, engine=engine, **routing))
        hashes = snapshot(output)
        words = external_words if candidate is not None else compile_recipe(recipe, output)
        if candidate is not None:
            (output / "candidate-input.hex").write_bytes(external_bytes)
        encoded = "".join(f"{word:04x}\n" for word in words)
        (output / "candidate.hex").write_text(encoded)
        (output / "programs").mkdir()
        (output / "programs/user-0.hex").write_text(encoded)
        (output / "raw").mkdir()
        program = dict(engines=[dict(words=words)], bits_per_word=16)
        program_id = program_hash(program)
        save(output / "firmware.json", dict(schema="recipe-preflight-firmware-v1", words=words,
             bits_per_word=16, source="external_hex" if candidate is not None else "repaired_compiler",
             candidate_sha256=sha(output / "candidate.hex"), program_sha256=program_id,
             recipe_sha256=sha(output / "recipe.json")))
        stimuli = generate(recipe)
        save(output / "stimuli.json", stimuli)
        if hardware_profile == "flex-v3":
            from experiments.recipe_preflight.routing_bench import make_bench as routing_bench
            bench = routing_bench(stimuli, {"user": program}, engine, **routing)
        elif hardware_profile == FLEX:
            from experiments.recipe_preflight.flex_bench import make_bench as flex_bench
            bench = flex_bench(stimuli, {"user": program}, engine)
        else:
            bench = make_bench("ours", stimuli, {"user": program})
        for leaf in ("programs", "raw"):
            bench = bench.replace('"/work/' + leaf + '/', '"' + str(output / leaf) + '/')
        (output / "bench.v").write_text(bench)
        commands = [
            [IVERILOG, "-g2012", "-s", "bench", "-o", str(output / "simulation.vvp"),
             str(output / "bench.v"), *[str(output / "source" / p) for p in selected["rtl_sources"]]],
            [VVP, str(output / "simulation.vvp")],
        ]
        save(output / "commands.json", commands)
        for command, leaf in zip(commands, ("compile.log", "simulation.log")):
            with (output / leaf).open("w") as log:
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                                        cwd=output, timeout=300)
            if result.returncode:
                raise RuntimeError(f"Simulator command exited {result.returncode}; inspect {leaf}")
        log = (output / "simulation.log").read_text()
        lines = log.splitlines()
        completions = [line[len("CASE_COMPLETE "):] for line in lines if line.startswith("CASE_COMPLETE ")]
        if lines.count("MATRIX_COMPLETE") != 1 or completions != [s["spec"]["id"] for s in stimuli]:
            raise RuntimeError("Simulation did not complete the declared matrix")
        observed = []
        for stimulus in stimuli:
            spec = stimulus["spec"]
            rows = []
            with (output / "raw" / (spec["id"] + ".csv")).open() as source:
                for values in csv.reader(source):
                    if len(values) != len(ROW_FIELDS):
                        raise ValueError("Raw pin observation field count changed")
                    rows.append(dict(zip(ROW_FIELDS, map(int, values))))
            observed.append(dict(id=spec["id"], spec=spec, rows=rows, program_sha256=program_id))
        save(output / "observations.json", dict(implementation="ours", cases=observed))
        preserved = unchanged(hashes, output)
        artifacts = ("hardware.json", "bench.v", "stimuli.json", "observations.json", "firmware.json",
                     "source-manifest.json", "commands.json", "compile.log", "simulation.log")
        save(output / "execution.json", dict(status="simulation_complete", cases=len(observed),
             commands=commands, source_unchanged=preserved, recipe_sha256=sha(output / "recipe.json"),
             program_sha256=program_id, candidate_sha256=sha(output / "candidate.hex"),
             artifact_sha256={name: sha(output / name) for name in artifacts},
             raw_sha256={s["spec"]["id"] + ".csv": sha(output / "raw" / (s["spec"]["id"] + ".csv"))
                         for s in stimuli}))
        if not preserved:
            raise RuntimeError("Source changed during execution")
        from experiments.recipe_preflight.audit import audit
        report = audit(output, recipe, hardware_profile=hardware_profile, engine=engine, **routing)
        if report.get("status") not in ("qualified", "rejected"):
            raise RuntimeError("Independent audit returned neither qualified nor rejected")
        save(output / "report.json", report)
        if report["status"] == "qualified":
            shutil.copyfile(output / "candidate.hex", output / "qualified.hex")
        return report
    except Exception as error:
        save(output / "invalid.json", dict(status="invalid", error_type=type(error).__name__,
             reason=str(error), scope="Invalid input, execution or evidence; no qualification claim"))
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recipe", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--hardware-profile", choices=PROFILES, default=LEGACY)
    parser.add_argument("--engine", type=int, default=0)
    parser.add_argument("--pin-mapping", type=lambda s: tuple(map(int, s.split(","))))
    parser.add_argument("--writable-mask", type=lambda s: int(s, 0))
    args = parser.parse_args()
    try:
        report = qualify(json.loads(args.recipe.read_text()), args.output, args.candidate, args.hardware_profile, args.engine, args.pin_mapping, args.writable_mask)
    except Exception as error:
        print(json.dumps(dict(status="invalid", reason=str(error))), file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "qualified" else 1


if __name__ == "__main__":
    sys.exit(main())
