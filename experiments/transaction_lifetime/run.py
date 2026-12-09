#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Execute the frozen legal-short-read gate on both original trigger programs.

The hypothesis was identified by source review. This is a targeted execution
gate, not an automatic counterexample discovery procedure. The independent
auditor decides protocol legality and trigger correctness from recorded pins.
No original compiler, firmware, public-loader bench or RTL is modified.
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.robust_trigger.run import load_programs, make_bench, program_hash
from experiments.robust_trigger.stimulus import Bus

HERE = "experiments/transaction_lifetime"
PLAN_SHA256 = "a2f14e7832154019e8e024e2370ff1f5dada506381504713cd49c6772a9dd773"
IMAGE = "sha256:2865102e90dd6dcb7295bb74f0a0d6f486e33621f386987c1ffb97dad970e80f"
ROW_FIELDS = ("t_ps", "sda", "scl", "event", "irq_n", "stimulus_drive", "output_mask",
              "output_value", "ui_in", "uio_in", "uo_out", "uio_out", "uio_oe",
              "rst_n", "ena", "host")
PROJECT_INPUTS = (
    HERE + "/plan.json", HERE + "/run.py", "LICENSE", "tools/protocol_program.py",
    "src/project.v", "src/programmable_output.v",
    "experiments/robust_trigger/plan.json", "experiments/robust_trigger/run.py",
    "experiments/robust_trigger/stimulus.py", "experiments/robust_trigger/program.py",
    "experiments/robust_trigger/tempo_program.py", "experiments/robust_trigger/source-lock.json",
    "experiments/robust_trigger/audit.py")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def generate(trace, scope):
    """Reuse the established wire primitives; change only complete read length."""
    recipe = scope["recipe"]
    address, pointer = recipe["address"], recipe["pointer"]
    bus = Bus(scope["half_period_ps"], scope["phase_ps"])
    if trace == "full_target":
        bus.read(address, pointer, [0, 0])
    else:
        bus.start()
        bus.byte(address << 1)
        bus.byte(pointer)
        bus.start()
        bus.byte((address << 1) | 1)
        bus.byte(0, 1)  # One complete data byte and controller NACK.
        bus.stop()
        if trace != "short_then_idle":
            bus.wait(4 * bus.half)
            if trace == "short_then_unrelated":
                bus.read(address ^ 2, pointer, [0, 0])
            elif trace == "short_then_target":
                bus.read(address, pointer, [0, 0])
            else:
                raise ValueError("undeclared trace: " + trace)
    bus.wait(10 * bus.half)
    return dict(spec=dict(id=trace, trace=trace, recipe=recipe["id"],
                         half_period_ps=scope["half_period_ps"], phase_ps=scope["phase_ps"]),
                events=bus.events, duration_ps=bus.t)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tempo-source", type=Path,
                        default=ROOT / "build/competitor-feasibility-01/tempo")
    args = parser.parse_args()
    output = args.output.resolve()
    tempo_source = args.tempo_source.resolve(strict=True)
    if ROOT / "build" not in output.parents or not output.name.startswith("transaction-lifetime-"):
        raise ValueError("Use a new build/transaction-lifetime-* execution directory")
    if digest(ROOT / HERE / "plan.json") != PLAN_SHA256:
        raise ValueError("Frozen transaction-lifetime plan changed")
    plan = json.loads((ROOT / HERE / "plan.json").read_text())
    scope = plan["scope"]
    source_map = {name: ROOT / name for name in PROJECT_INPUTS}
    lock = json.loads((ROOT / "experiments/robust_trigger/source-lock.json").read_text())
    for name, metadata in lock["files"].items():
        original = tempo_source / name
        if digest(original) != metadata["sha256"]:
            raise ValueError("Pinned Tempo source changed: " + name)
        relative = Path(name).relative_to("protocol_emulator")
        source_map["vendor/" + str(relative)] = original
    manifest = {name: digest(path) for name, path in source_map.items()}
    output.mkdir(parents=True, exist_ok=False)
    save(output / "status.json", dict(status="preparing"))
    (output / "plan.json").write_bytes((ROOT / HERE / "plan.json").read_bytes())
    for name, path in source_map.items():
        target = output / "source" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(path.read_bytes())
    save(output / "source-manifest.json", manifest)
    docker = ["docker", "--host", "unix://" + str(Path.home() / ".docker/run/docker.sock")]
    image = json.loads(subprocess.check_output(docker + ["image", "inspect", IMAGE], text=True))[0]
    if image["Id"] != IMAGE or image["Architecture"] != "arm64" or image["Os"] != "linux":
        raise ValueError("Unexpected local runtime identity")
    save(output / "runtime.json", image)
    stimuli = [generate(trace, scope) for trace in scope["traces"]]
    save(output / "stimuli.json", stimuli)
    all_observations, executions = [], []
    for implementation in scope["implementations"]:
        directory = output / implementation
        directory.mkdir()
        (directory / "programs").mkdir()
        (directory / "raw").mkdir()
        programs = load_programs(implementation, dict(recipes=[scope["recipe"]]), tempo_source)
        for rid, program in programs.items():
            for index, engine in enumerate(program["engines"]):
                (directory / "programs" / f"{rid}-{index}.hex").write_text("".join(
                    f"{word:0{program['bits_per_word']//4}x}\n" for word in engine["words"]))
                if "source" in engine:
                    (directory / "programs" / f"{rid}-{index}.asm").write_text(engine["source"])
            program["program_sha256"] = program_hash(program)
        save(directory / "firmware.json", programs)
        (directory / "bench.v").write_text(make_bench(implementation, stimuli, programs))
        rtl = (["src/project.v", "src/programmable_output.v"] if implementation == "ours"
               else ["vendor/src/tt_um_protocol_emulator.v", "vendor/src/tempo_core.v",
                     "vendor/src/tempo_fifo.v"])
        common = docker + ["run", "--rm", "--pull", "never", "--platform", "linux/arm64",
            "--init", "--user", "%d:%d" % (os.getuid(), os.getgid()), "--network", "none",
            "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=256m,mode=1777",
            "--mount", "type=bind,source=%s,target=/source,readonly" % (output / "source"),
            "--mount", "type=bind,source=%s,target=/work" % directory,
            "--workdir", "/work", "--entrypoint", "/usr/bin/env", IMAGE]
        commands = [common + ["/opt/oss-cad-suite/bin/iverilog", "-g2012", "-s", "bench",
                    "-o", "/work/simulation.vvp", "/work/bench.v"] + ["/source/" + n for n in rtl],
                    common + ["/opt/oss-cad-suite/bin/vvp", "/work/simulation.vvp"]]
        save(directory / "commands.json", commands)
        for command, log_name in zip(commands, ("compile.log", "simulation.log")):
            with (directory / log_name).open("w") as log:
                process = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=300)
            if process.returncode:
                save(output / "status.json", dict(status="execution_failed", implementation=implementation,
                    log=str(Path(implementation) / log_name), returncode=process.returncode))
                raise RuntimeError("See retained " + str(directory / log_name))
        log_text = (directory / "simulation.log").read_text()
        if "MATRIX_COMPLETE" not in log_text or any(
                "CASE_COMPLETE " + trace not in log_text for trace in scope["traces"]):
            raise RuntimeError("Declared matrix did not finish: " + implementation)
        observations = []
        for stimulus in stimuli:
            spec = stimulus["spec"]
            rows = []
            with (directory / "raw" / (spec["id"] + ".csv")).open() as stream:
                for values in csv.reader(stream):
                    if len(values) != len(ROW_FIELDS):
                        raise ValueError("Wrong raw observation column count")
                    rows.append(dict(zip(ROW_FIELDS, map(int, values))))
            case = dict(id=spec["id"], spec=spec, rows=rows,
                        program_sha256=programs[spec["recipe"]]["program_sha256"])
            observations.append(case)
            all_observations.append(dict(implementation=implementation, **case))
        save(directory / "observations.json", dict(implementation=implementation, cases=observations))
        execution = dict(status="simulation_complete", implementation=implementation,
            cases=len(observations), image=IMAGE, network="none",
            conclusion="execution only; independent wire audit determines correctness",
            generated_bench_sha256=digest(directory / "bench.v"),
            program_manifest_sha256=digest(directory / "firmware.json"),
            raw_sha256={p.name: digest(p) for p in sorted((directory / "raw").glob("*.csv"))})
        save(directory / "execution.json", execution)
        executions.append(execution)
        save(output / "observations.json", dict(schema="transaction-lifetime-observations-v1",
                                                cases=all_observations))
    unchanged = manifest == {name: digest(path) for name, path in source_map.items()}
    if len(all_observations) != scope["cases"]:
        raise RuntimeError("Wrong complete case count")
    save(output / "execution.json", dict(status="simulation_complete", cases=len(all_observations),
        plan_sha256=PLAN_SHA256, image=IMAGE, source_unchanged=unchanged, implementations=executions,
        stimuli_sha256=digest(output / "stimuli.json"),
        observations_sha256=digest(output / "observations.json"),
        conclusion="execution only; independent wire audit determines correctness"))
    save(output / "status.json", dict(status="simulation_complete", cases=len(all_observations),
                                     source_unchanged=unchanged))
    if not unchanged:
        raise RuntimeError("Source changed during execution")
    print(json.dumps(dict(status="simulation_complete", cases=len(all_observations), output=str(output))))


if __name__ == "__main__":
    main()
