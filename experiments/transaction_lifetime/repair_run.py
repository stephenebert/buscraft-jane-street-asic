#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Execute the separately frozen firmware repair gates, without editing old inputs.

Wire gates reuse the original public loader and bus primitives. The native gate
uses the actual firmware from the newly audited qualification, and executes the
unchanged native gate's inside entry point. This runner checks execution only;
the separate independent auditor decides functional acceptance.
"""
import argparse
import csv
import hashlib
import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.robust_trigger.run import make_bench, program_hash
from experiments.robust_trigger.stimulus import Bus, cases, generate
from experiments.transaction_lifetime.run import generate as lifetime_stop

HERE = "experiments/transaction_lifetime"
ROBUST = "experiments/robust_trigger"
PLAN_SHA = "580b3d0648062581a113ee57a525e8ce20447e0d99f9bf287700581f7de28abb"
ROBUST_SHA = "9de9c1c701de2488504257006c74116369d40b550a8807a20c34e71c1d98d01b"
LIFETIME_SHA = "a2f14e7832154019e8e024e2370ff1f5dada506381504713cd49c6772a9dd773"
CANDIDATE_SHA = "44afae9333b29252052ca53b70657fc6bf75f0590a18265cf82bba3f61d39bee"
IMAGE = "sha256:2865102e90dd6dcb7295bb74f0a0d6f486e33621f386987c1ffb97dad970e80f"
ROW_FIELDS = ("t_ps", "sda", "scl", "event", "irq_n", "stimulus_drive", "output_mask",
              "output_value", "ui_in", "uio_in", "uo_out", "uio_out", "uio_oe",
              "rst_n", "ena", "host")
INPUTS = ([HERE + "/" + n for n in ("repair-plan.json", "repair_run.py", "program.py", "plan.json", "run.py")]
    + [ROBUST + "/" + n for n in ("plan.json", "source-lock.json", "run.py", "stimulus.py", "program.py",
                                   "tempo_program.py", "native_gate.py", "native_bench.py", "audit.py", "native_audit.py")]
    + ["experiments/mcp23017_autonomous/" + n for n in ("bench.py", "peer.py", "native.py", "shim.c", "program.py", "audit.py")]
    + ["src/project.v", "src/programmable_output.v", "test/test_programmable_output.py",
       "tools/protocol_program.py", "tools/uart_program.py", "LICENSE"])


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + "\n")


def lifetime_stimuli(robust, plan):
    scope = plan["scope"]
    stimuli = []
    for half, phase in itertools.product(robust["controller_half_period_ps"], robust["source_phase_ps"]):
        timed = dict(scope, half_period_ps=half, phase_ps=phase)
        for trace in scope["traces"]:
            item = lifetime_stop(trace, timed)
            item["spec"].update(id=f"{trace}-stop-h{half}-p{phase}", termination="stop")
            stimuli.append(item)
        recipe = scope["recipe"]
        for trace in ("short_then_unrelated", "short_then_target"):
            bus = Bus(half, phase)
            address, pointer = recipe["address"], recipe["pointer"]
            bus.start()
            bus.byte(address << 1)
            bus.byte(pointer)
            bus.start()
            bus.byte((address << 1) | 1)
            bus.byte(0, 1)
            # After the complete byte and controller NACK, immediately begin
            # a legal repeated START. There is no STOP or artificial idle gap.
            bus.read(address ^ 2 if trace == "short_then_unrelated" else address, pointer, [0, 0])
            bus.wait(10 * half)
            stimuli.append(dict(spec=dict(id=f"{trace}-restart-h{half}-p{phase}", trace=trace,
                termination="restart", recipe=recipe["id"], half_period_ps=half, phase_ps=phase),
                events=bus.events, duration_ps=bus.t))
    if len(stimuli) != 24:
        raise ValueError("Frozen lifetime count changed")
    return stimuli


def snapshot(output, stage):
    expected = {HERE + "/repair-plan.json": PLAN_SHA, HERE + "/program.py": CANDIDATE_SHA,
                HERE + "/plan.json": LIFETIME_SHA, ROBUST + "/plan.json": ROBUST_SHA}
    for name, checksum in expected.items():
        if digest(ROOT / name) != checksum:
            raise ValueError("Frozen input changed: " + name)
    source_map = {name: ROOT / name for name in INPUTS}
    manifest = {name: digest(path) for name, path in source_map.items()}
    output.mkdir(parents=True, exist_ok=False)
    save(output / "status.json", dict(status="preparing", stage=stage))
    for name, path in source_map.items():
        target = output / "source" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    save(output / "source-manifest.json", manifest)
    shutil.copyfile(ROOT / HERE / "repair-plan.json", output / "repair-plan.json")
    shutil.copyfile(ROOT / (HERE if stage == "lifetime" else ROBUST) / "plan.json", output / "plan.json")
    save(output / "candidate-binding.json", dict(candidate_compiler=HERE + "/program.py",
        candidate_compiler_sha256=CANDIDATE_SHA, repair_plan_sha256=PLAN_SHA,
        original_compiler=ROBUST + "/program.py", original_compiler_sha256=manifest[ROBUST + "/program.py"],
        compiler_scope="Separate byte-0/1 compiler; original compiler and all original RTL/fixtures unchanged"))
    return source_map, manifest


def wire_gate(args, output, docker, manifest, source_map):
    robust = json.loads((output / "source" / ROBUST / "plan.json").read_text())
    lifetime = json.loads((output / "source" / HERE / "plan.json").read_text())
    recipes = robust["recipes"] if args.stage == "qualification" else [lifetime["scope"]["recipe"]]
    # Compile from the exact copied candidate and copied old helper modules.
    code = ("import json,sys;sys.path.insert(0,sys.argv[1]);"
            "from experiments.transaction_lifetime.program import firmware;"
            "rs=json.loads(sys.argv[2]);"
            "print(json.dumps({r['id']:{'engines':[{'words':firmware(r).words}],"
            "'bits_per_word':16} for r in rs}))")
    compiler = [sys.executable, "-B", "-I", "-c", code, str(output / "source"), json.dumps(recipes)]
    save(output / "compiler-command.json", compiler)
    programs = json.loads(subprocess.check_output(compiler, cwd=output / "source", text=True))
    (output / "programs").mkdir()
    (output / "raw").mkdir()
    for rid, program in programs.items():
        words = program["engines"][0]["words"]
        if not 1 <= len(words) <= 64:
            raise ValueError("Program exceeds unchanged memory")
        (output / "programs" / f"{rid}-0.hex").write_text("".join(f"{w:04x}\n" for w in words))
        program["program_sha256"] = program_hash(program)
    save(output / "firmware.json", programs)
    by_id = {r["id"]: r for r in recipes}
    stimuli = ([generate(spec, by_id[spec["recipe"]]) for spec in cases(robust)]
               if args.stage == "qualification" else lifetime_stimuli(robust, lifetime))
    save(output / "stimuli.json", stimuli)
    (output / "bench.v").write_text(make_bench("ours", stimuli, programs))
    commands = [["/opt/oss-cad-suite/bin/iverilog", "-g2012", "-s", "bench", "-o",
                 "/work/simulation.vvp", "/work/bench.v", "/work/source/src/project.v",
                 "/work/source/src/programmable_output.v"],
                ["/opt/oss-cad-suite/bin/vvp", "/work/simulation.vvp"]]
    common = docker + ["run", "--rm", "--pull", "never", "--platform", "linux/arm64", "--init",
        "--user", f"{os.getuid()}:{os.getgid()}", "--network", "none", "--read-only",
        "--tmpfs", "/tmp:rw,nosuid,nodev,size=256m,mode=1777",
        "--mount", f"type=bind,source={output},target=/work",
        "--mount", f"type=bind,source={output / 'source'},target=/work/source,readonly",
        "--workdir", "/work", "--entrypoint", "/usr/bin/env", IMAGE]
    save(output / "commands.json", [common + c for c in commands])
    for command, log_name in zip(commands, ("compile.log", "simulation.log")):
        with (output / log_name).open("w") as log:
            result = subprocess.run(common + command, stdout=log, stderr=subprocess.STDOUT, timeout=300)
        if result.returncode:
            save(output / "status.json", dict(status="execution_failed", log=log_name, returncode=result.returncode))
            raise RuntimeError("See retained " + str(output / log_name))
    log = (output / "simulation.log").read_text()
    if "MATRIX_COMPLETE" not in log or any("CASE_COMPLETE " + s["spec"]["id"] not in log for s in stimuli):
        raise RuntimeError("Declared execution matrix did not finish")
    observations = []
    for stimulus in stimuli:
        spec, rows = stimulus["spec"], []
        with (output / "raw" / (spec["id"] + ".csv")).open() as stream:
            for values in csv.reader(stream):
                if len(values) != len(ROW_FIELDS):
                    raise ValueError("Wrong raw observation column count")
                rows.append(dict(zip(ROW_FIELDS, map(int, values))))
        observations.append(dict(id=spec["id"], spec=spec, rows=rows,
                                 program_sha256=programs[spec["recipe"]]["program_sha256"]))
    save(output / "observations.json", dict(implementation="ours", cases=observations))
    unchanged = manifest == {n: digest(p) for n, p in source_map.items()}
    save(output / "execution.json", dict(status="simulation_complete", implementation="ours", stage=args.stage,
        cases=len(observations), commands=commands, image=IMAGE, network="none", source_unchanged=unchanged,
        repair_plan_sha256=PLAN_SHA, candidate_compiler_sha256=CANDIDATE_SHA,
        note="Execution only; the independent raw-wire auditor determines functional acceptance."))
    save(output / "status.json", dict(status="awaiting_independent_audit", cases=len(observations), source_unchanged=unchanged))
    if not unchanged:
        raise RuntimeError("Source changed during execution")


def native_gate(args, output, docker, manifest, source_map):
    from experiments.mcp23017_autonomous.native import SOURCES, validate
    cache = args.source_cache.resolve(strict=True)
    validate(cache)
    if args.qualification is None or args.qualification_audit is None:
        raise ValueError("Native requires the newly passed independent qualification and receipt")
    qualified = args.qualification.resolve(strict=True)
    receipt = args.qualification_audit.resolve(strict=True)
    audit = json.loads(receipt.read_text())
    if not (audit["status"] == "passed" and audit["passed_cases"] == 112 and audit["failed_cases"] == 0
            and audit["implementation"] == "ours" and audit["plan_sha256"] == ROBUST_SHA
            and audit["repair_plan_sha256"] == PLAN_SHA):
        raise ValueError("Qualification receipt does not pass this frozen candidate gate")
    for key, filename in (("observations_sha256", "observations.json"), ("firmware_sha256", "firmware.json"),
                          ("source_manifest_sha256", "source-manifest.json"), ("bench_sha256", "bench.v")):
        if audit[key] != digest(qualified / filename):
            raise ValueError("Qualification receipt mismatch: " + filename)
    qualified_manifest = json.loads((qualified / "source-manifest.json").read_text())
    for name in (HERE + "/program.py", HERE + "/repair-plan.json", "src/project.v", "src/programmable_output.v"):
        if manifest[name] != qualified_manifest[name]:
            raise ValueError("Qualified candidate/RTL changed: " + name)
    plan = json.loads((output / "plan.json").read_text())
    firmware = json.loads((qualified / "firmware.json").read_text())["mcp"]
    recipe = next(r for r in plan["recipes"] if r["id"] == "mcp")
    matrix_cases = [dict(id=f"ours-{prefix}-{variant}-h{half}-p{phase}", implementation="ours",
        prefix=prefix, variant=variant, condition="during_intfb", half_period_clocks=half // 50000,
        phase_ns=phase // 1000) for prefix, variant, half, phase in itertools.product(plan["prefixes"],
            SOURCES, plan["controller_half_period_ps"], plan["source_phase_ps"])]
    if len(matrix_cases) != 84 or len(firmware["engines"][0]["words"]) != 64:
        raise ValueError("Frozen native matrix/program changed")
    save(output / "matrix.json", dict(implementation="ours", recipe=recipe, program=firmware,
        cases=matrix_cases, scope="Identical isolated wire-prefix/idle-handoff fixture for both cores"))
    shutil.copyfile(receipt, output / "qualification-audit.json")
    shutil.copyfile(qualified / "firmware.json", output / "qualification-firmware.json")
    save(output / "gate-plan.json", dict(status="declared_before_execution", plan_sha256=ROBUST_SHA,
        repair_plan_sha256=PLAN_SHA, candidate_compiler_sha256=CANDIDATE_SHA, implementation="ours",
        clock_hz=20000000, controller_step_ps=50000, qualification_audit_sha256=digest(receipt),
        qualification_firmware_sha256=digest(qualified / "firmware.json"),
        qualification_directory=str(qualified), program_sha256=firmware["program_sha256"], cases=84,
        controller_phase_rule="First tick at or after request idle on arm_command_end_ps+1+source_phase_ps modulo50000ps; subsequent ticks every50000ps",
        fixture="Preconstruct unchanged peer once before arm; replay bus-isolated resolved-wire prefix; connect at idle without state reset; unchanged native handlers and coupled peer thereafter"))
    upstream = output / "upstream"
    upstream.mkdir()
    for name in [row[0] for row in SOURCES.values()] + ["Linux-GPL-2.0.txt"]:
        shutil.copyfile(cache / name, upstream / name)
    command = docker + ["run", "--rm", "--pull", "never", "--platform", "linux/arm64", "--init",
        "--user", f"{os.getuid()}:{os.getgid()}", "--network", "none", "--read-only",
        "--tmpfs", "/tmp:rw,nosuid,nodev,size=512m,mode=1777",
        "--mount", f"type=bind,source={output / 'source'},target=/work,readonly",
        "--mount", f"type=bind,source={upstream},target=/upstream,readonly",
        "--mount", f"type=bind,source={output},target=/out", "--workdir", "/work",
        "--env", "PYTHONDONTWRITEBYTECODE=1", "--entrypoint", "/usr/local/bin/python3", IMAGE,
        "/work/" + ROBUST + "/native_gate.py", "--inside", "--implementation", "ours",
        "--output", "/out", "--source-cache", "/upstream"]
    save(output / "command.json", command)
    save(output / "status.json", dict(status="running", cases=84, implementation="ours"))
    with (output / "container.log").open("w") as log:
        result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=1860)
    unchanged = manifest == {n: digest(p) for n, p in source_map.items()}
    save(output / "finish.json", dict(returncode=result.returncode, sources_unchanged=unchanged))
    save(output / "status.json", dict(status="awaiting_independent_audit" if result.returncode == 0 and unchanged
        else "execution_failed", cases=84, implementation="ours"))
    if result.returncode or not unchanged:
        raise RuntimeError("Inspect retained native logs and observations")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("qualification", "lifetime", "native"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-cache", type=Path, default=ROOT / "build/application-search-20261002")
    parser.add_argument("--qualification", type=Path)
    parser.add_argument("--qualification-audit", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if ROOT / "build" not in output.parents or not output.name.startswith("transaction-lifetime-repair-"):
        raise ValueError("Use a fresh build/transaction-lifetime-repair-* directory")
    source_map, manifest = snapshot(output, args.stage)
    docker = ["docker", "--host", "unix://" + str(Path.home() / ".docker/run/docker.sock")]
    image = json.loads(subprocess.check_output(docker + ["image", "inspect", IMAGE], text=True))[0]
    if image["Id"] != IMAGE or image["Architecture"] != "arm64" or image["Os"] != "linux":
        raise ValueError("Unexpected local runtime identity")
    save(output / "runtime.json", image)
    save(output / "image.json", image)
    if args.stage == "native":
        native_gate(args, output, docker, manifest, source_map)
    else:
        wire_gate(args, output, docker, manifest, source_map)
    print(json.dumps(dict(status="execution_complete", stage=args.stage, output=str(output))))


if __name__ == "__main__":
    main()
