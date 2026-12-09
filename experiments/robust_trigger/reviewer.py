#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Reproduce qualification and the native race inside the reviewer container.

Only file locations change from the standalone fixtures. The compiled words,
traffic generator, corrected native bench, peer and historical handlers remain
unchanged. This adapter does not start Docker or use earlier build evidence.
"""
import argparse
import csv
import hashlib
import itertools
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.robust_trigger import run as qualification
from experiments.robust_trigger.stimulus import cases, generate
from experiments.mcp23017_autonomous.native import SOURCES, validate

HERE = "experiments/robust_trigger/"
COMMON = [HERE + n for n in ("plan.json", "program.py", "stimulus.py", "run.py", "audit.py",
          "native_gate.py", "native_bench.py", "native_audit.py", "reviewer.py", "reviewer_audit.py", "viewer.py",
          "LICENSE.GPL-2.0")]
COMMON += ["tools/protocol_program.py", "tools/uart_program.py", "LICENSE", "src/project.v", "src/programmable_output.v"]
NATIVE = COMMON + ["experiments/mcp23017_autonomous/" + n for n in
    ("bench.py", "peer.py", "native.py", "shim.c", "program.py", "audit.py")]
NATIVE += ["test/test_programmable_output.py"]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + "\n")


def snapshot(directory, names):
    result = {}
    for name in names:
        original = ROOT / name
        copied = directory / "source" / name
        copied.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original, copied)
        result[name] = sha(original)
    save(directory / "source-manifest.json", result)
    return result


def preserved(manifest):
    return all(sha(ROOT / name) == value for name, value in manifest.items())


def runtime(directory, aggregate):
    image = json.loads((aggregate / "container-image.json").read_text())[0]
    config = json.loads((aggregate / "container-config.json").read_text())[0]
    assert image["Id"] == config["Image"]
    assert image["Architecture"] == "arm64" and image["Os"] == "linux"
    assert config["HostConfig"]["NetworkMode"] == "none" and config["HostConfig"]["ReadonlyRootfs"]
    assert next(m for m in config["Mounts"] if m["Destination"] == "/work")["RW"] is False
    save(directory / "image.json", image)
    shutil.copyfile(aggregate / "container-config.json", directory / "container-config.json")
    save(directory / "runtime.json", {k: image[k] for k in ("Id", "Os", "Architecture", "Created")})
    save(directory / "runtime-binding.json", dict(mode="existing_readonly_reviewer_container",
        image_id=image["Id"], config_sha256=sha(directory / "container-config.json"),
        output_container_path=str(directory.resolve()), source_container_path="/work"))
    return image["Id"]


def run_qualification(directory, aggregate):
    directory.mkdir(exist_ok=False)
    image_id = runtime(directory, aggregate)
    assert sha(ROOT / HERE / "plan.json") == qualification.FROZEN
    shutil.copyfile(ROOT / HERE / "plan.json", directory / "plan.json")
    plan = json.loads((directory / "plan.json").read_text())
    programs = qualification.load_programs("ours", plan)
    (directory / "programs").mkdir()
    (directory / "raw").mkdir()
    for rid, program in programs.items():
        for i, engine in enumerate(program["engines"]):
            (directory / "programs" / f"{rid}-{i}.hex").write_text("".join(f"{w:04x}\n" for w in engine["words"]))
        program["program_sha256"] = qualification.program_hash(program)
    save(directory / "firmware.json", programs)
    recipes = {r["id"]: r for r in plan["recipes"]}
    stimuli = [generate(spec, recipes[spec["recipe"]]) for spec in cases(plan)]
    save(directory / "stimuli.json", stimuli)
    bench = qualification.make_bench("ours", stimuli, programs)
    for leaf in ("programs", "raw"):
        bench = bench.replace('"/work/' + leaf + '/', '"' + str(directory / leaf) + '/')
    assert '"/work/programs/' not in bench and '"/work/raw/' not in bench
    (directory / "bench.v").write_text(bench)
    manifest = snapshot(directory, COMMON)
    commands = [["/opt/oss-cad-suite/bin/iverilog", "-g2012", "-s", "bench", "-o",
        str(directory / "simulation.vvp"), str(directory / "bench.v"),
        str(directory / "source/src/project.v"), str(directory / "source/src/programmable_output.v")],
        ["/opt/oss-cad-suite/bin/vvp", str(directory / "simulation.vvp")]]
    for argv, name in zip(commands, ("compile.log", "simulation.log")):
        with (directory / name).open("w") as log:
            result = subprocess.run(argv, stdout=log, stderr=subprocess.STDOUT, timeout=300)
        if result.returncode:
            save(directory / "execution.json", dict(status="execution_failed", command=argv, returncode=result.returncode))
            raise RuntimeError("Qualification failed: " + name)
    assert "MATRIX_COMPLETE" in (directory / "simulation.log").read_text()
    fields = ("t_ps", "sda", "scl", "event", "irq_n", "stimulus_drive", "output_mask", "output_value",
              "ui_in", "uio_in", "uo_out", "uio_out", "uio_oe", "rst_n", "ena", "host")
    observations = []
    for case in stimuli:
        spec = case["spec"]
        with (directory / "raw" / (spec["id"] + ".csv")).open() as source:
            raw = []
            for row in csv.reader(source):
                assert len(row) == len(fields)
                raw.append(dict(zip(fields, map(int, row))))
        observations.append(dict(id=spec["id"], spec=spec, rows=raw,
                                 program_sha256=programs[spec["recipe"]]["program_sha256"]))
    save(directory / "observations.json", dict(implementation="ours", cases=observations))
    assert preserved(manifest)
    save(directory / "execution.json", dict(status="simulation_complete", implementation="ours", cases=112,
        commands=commands, image=image_id, network="none", source_unchanged=True,
        scope="Fresh deterministic public-wire qualification inside existing reviewer container"))
    from experiments.robust_trigger.reviewer_audit import audit_qualification
    audited = audit_qualification(directory)
    save(directory / "audit.json", audited)
    assert audited["status"] == "passed" and audited["passed_cases"] == 112
    return programs


def run_native(directory, aggregate, cache, programs):
    validate(cache)
    runtime(directory, aggregate)
    plan = json.loads((ROOT / HERE / "plan.json").read_text())
    recipe = next(r for r in plan["recipes"] if r["id"] == "mcp")
    matrix = [dict(id=f"ours-{prefix}-{variant}-h{half}-p{phase}", implementation="ours",
        prefix=prefix, variant=variant, condition="during_intfb", half_period_clocks=half // 50000,
        phase_ns=phase // 1000) for prefix, variant, half, phase in itertools.product(
            plan["prefixes"], SOURCES, plan["controller_half_period_ps"], plan["source_phase_ps"])]
    assert len(matrix) == 84
    save(directory / "matrix.json", dict(implementation="ours", recipe=recipe, program=programs["mcp"],
        cases=matrix, scope="Unchanged isolated-prefix/idle-handoff fixture and corrected native controller epoch"))
    shutil.copyfile(ROOT / HERE / "plan.json", directory / "plan.json")
    for source, dest in (("audit.json", "qualification-audit.json"), ("firmware.json", "qualification-firmware.json")):
        shutil.copyfile(directory / "qualification" / source, directory / dest)
    manifest = snapshot(directory, NATIVE)
    save(directory / "gate-plan.json", dict(status="declared_before_execution", implementation="ours", cases=84,
        plan_sha256=qualification.FROZEN, clock_hz=20000000, controller_step_ps=50000,
        qualification_audit_sha256=sha(directory / "qualification-audit.json"),
        qualification_firmware_sha256=sha(directory / "qualification-firmware.json"),
        program_sha256=programs["mcp"]["program_sha256"],
        controller_phase_rule="First tick at or after request idle on arm_command_end_ps+1+source_phase_ps modulo50000ps; subsequent ticks every50000ps",
        fixture="Preconstruct unchanged peer once before arm; isolated wire prefix then idle handoff with no reset or state restoration"))
    (directory / "upstream").mkdir()
    for name in [s[0] for s in SOURCES.values()] + ["Linux-GPL-2.0.txt"]:
        shutil.copyfile(cache / name, directory / "upstream" / name)
    command = [sys.executable, str(ROOT / HERE / "native_gate.py"), "--inside", "--implementation", "ours",
               "--output", str(directory), "--source-cache", str(directory / "upstream")]
    save(directory / "command.json", dict(mode="existing_reviewer_container", argv=command))
    code = 2
    try:
        with (directory / "native-launcher.log").open("w") as log:
            proc = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=1860)
        code = proc.returncode
    finally:
        save(directory / "finish.json", dict(returncode=code, sources_unchanged=preserved(manifest)))
    assert code == 0 and preserved(manifest), "Native suite failed; retain logs"
    from experiments.robust_trigger.reviewer_audit import audit_native
    audited = audit_native(directory)
    save(directory / "audit.json", audited)
    assert audited["status"] == "passed" and audited["passed_cases"] == 84
    from experiments.robust_trigger.viewer import generate as viewer
    viewer(directory)
    return audited


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-cache", type=Path, required=True)
    args = parser.parse_args()
    directory = args.output.resolve()
    if not directory.is_relative_to(ROOT / "build"):
        parser.error("Output must be inside the reviewer build mount")
    directory.mkdir(exist_ok=False)
    aggregate = directory.parent
    programs = run_qualification(directory / "qualification", aggregate)
    audited = run_native(directory, aggregate, args.source_cache.resolve(), programs)
    print(json.dumps(dict(status="passed", qualification_cases=112, native_cases=84,
                         decoded_register_reads=audited["decoded_register_reads"])))


if __name__ == "__main__":
    main()
