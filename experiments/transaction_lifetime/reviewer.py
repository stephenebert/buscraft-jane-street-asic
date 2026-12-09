#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the frozen 64-word repair gates inside the existing reviewer container.

This adapter never starts Docker and never reads a previous run. The repaired helper profile is separately pinned; its generated firmware and
bench bytes must still match the historical identities before execution.
"""
import argparse
import csv
import itertools
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.transaction_lifetime import repair_run as original
from experiments.robust_trigger.reviewer import runtime, sha, save, preserved
from experiments.robust_trigger.run import make_bench, program_hash
from experiments.robust_trigger.stimulus import cases, generate
from experiments.mcp23017_autonomous.native import SOURCES, validate

HERE = "experiments/transaction_lifetime/"
INPUTS = sorted(set(original.INPUTS + ['tools/hardware_profile.py',
    'tools/retained_source_versions.py', 'tools/evidence_source_policy.py'] + [HERE + n for n in
    ("audit.py", "repair_audit.py", "reviewer.py", "reviewer_audit.py", "viewer.py")]
    + ["experiments/robust_trigger/" + n for n in ("reviewer.py", "reviewer_audit.py")]))
COMPILER_CODE = ("import json,sys;sys.path.insert(0,sys.argv[1]);"
    "from experiments.transaction_lifetime.program import firmware;"
    "rs=json.loads(sys.argv[2]);"
    "print(json.dumps({r['id']:{'engines':[{'words':firmware(r).words}],"
    "'bits_per_word':16} for r in rs}))")


def prepare(directory, stage, aggregate):
    source_map, manifest = original.snapshot(directory, stage)
    for name in INPUTS:
        source = ROOT / name
        destination = directory / "source" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        manifest[name] = sha(source)
    save(directory / "source-manifest.json", manifest)
    image = runtime(directory, aggregate)
    return manifest, image


def run_wire(directory, stage, aggregate):
    manifest, image = prepare(directory, stage, aggregate)
    robust = json.loads((ROOT / original.ROBUST / "plan.json").read_text())
    lifetime = json.loads((ROOT / HERE / "plan.json").read_text())
    recipes = robust["recipes"] if stage == "qualification" else [lifetime["scope"]["recipe"]]
    command = [sys.executable, "-B", "-I", "-c", COMPILER_CODE, str(directory / "source"), json.dumps(recipes)]
    save(directory / "compiler-command.json", command)
    programs = json.loads(subprocess.check_output(command, cwd=directory / "source", text=True))
    (directory / "programs").mkdir()
    (directory / "raw").mkdir()
    for rid, program in programs.items():
        words = program["engines"][0]["words"]
        if len(words) != {"mcp": 64, "changed": 57}[rid]:
            raise ValueError("Frozen recipe word count changed")
        (directory / "programs" / (rid + "-0.hex")).write_text("".join(f"{word:04x}\n" for word in words))
        program["program_sha256"] = program_hash(program)
    save(directory / "firmware.json", programs)
    by_id = {recipe["id"]: recipe for recipe in recipes}
    stimuli = ([generate(spec, by_id[spec["recipe"]]) for spec in cases(robust)] if stage == "qualification"
               else original.lifetime_stimuli(robust, lifetime))
    save(directory / "stimuli.json", stimuli)
    bench = make_bench("ours", stimuli, programs)
    for leaf in ("programs", "raw"):
        bench = bench.replace('"/work/' + leaf + '/', '"' + str(directory / leaf) + '/')
    (directory / "bench.v").write_text(bench)
    commands = [["/opt/oss-cad-suite/bin/iverilog", "-g2012", "-s", "bench", "-o",
        str(directory / "simulation.vvp"), str(directory / "bench.v"),
        str(directory / "source/src/project.v"), str(directory / "source/src/programmable_output.v")],
        ["/opt/oss-cad-suite/bin/vvp", str(directory / "simulation.vvp")]]
    for argv, leaf in zip(commands, ("compile.log", "simulation.log")):
        with (directory / leaf).open("w") as log:
            result = subprocess.run(argv, stdout=log, stderr=subprocess.STDOUT, timeout=300)
        if result.returncode:
            save(directory / "execution.json", dict(status="execution_failed", command=argv, returncode=result.returncode))
            raise RuntimeError("Wire gate failed: " + leaf)
    log = (directory / "simulation.log").read_text()
    if "MATRIX_COMPLETE" not in log or not all("CASE_COMPLETE " + s["spec"]["id"] in log for s in stimuli):
        raise RuntimeError("Wire matrix did not complete")
    observations = []
    for stimulus in stimuli:
        spec, rows = stimulus["spec"], []
        with (directory / "raw" / (spec["id"] + ".csv")).open() as stream:
            for values in csv.reader(stream):
                if len(values) != len(original.ROW_FIELDS):
                    raise ValueError("Raw observation field count changed")
                rows.append(dict(zip(original.ROW_FIELDS, map(int, values))))
        observations.append(dict(id=spec["id"], spec=spec, rows=rows,
            program_sha256=programs[spec["recipe"]]["program_sha256"]))
    save(directory / "observations.json", dict(implementation="ours", cases=observations))
    save(directory / "execution.json", dict(status="simulation_complete", implementation="ours", stage=stage,
        cases=len(observations), commands=commands, image=image, network="none", source_unchanged=preserved(manifest),
        repair_plan_sha256=original.PLAN_SHA, candidate_compiler_sha256=original.CANDIDATE_SHA))
    from experiments.transaction_lifetime.reviewer_audit import audit_wire
    audited = audit_wire(directory, stage)
    save(directory / "audit.json", audited)
    save(directory / "status.json", dict(status="passed", cases=len(observations)))
    return programs


def run_native(directory, aggregate, cache, qualification, programs):
    validate(cache)
    manifest, _ = prepare(directory, "native", aggregate)
    plan = json.loads((directory / "plan.json").read_text())
    recipe = next(r for r in plan["recipes"] if r["id"] == "mcp")
    matrix = [dict(id=f"ours-{prefix}-{variant}-h{half}-p{phase}", implementation="ours",
        prefix=prefix, variant=variant, condition="during_intfb", half_period_clocks=half // 50000,
        phase_ns=phase // 1000) for prefix, variant, half, phase in itertools.product(
            plan["prefixes"], SOURCES, plan["controller_half_period_ps"], plan["source_phase_ps"])]
    if len(matrix) != 84:
        raise ValueError("Frozen native matrix changed")
    save(directory / "matrix.json", dict(implementation="ours", recipe=recipe, program=programs["mcp"], cases=matrix))
    for source, target in (("audit.json", "qualification-audit.json"), ("firmware.json", "qualification-firmware.json")):
        shutil.copyfile(qualification / source, directory / target)
    save(directory / "gate-plan.json", dict(status="declared_before_execution", implementation="ours", cases=84,
        plan_sha256=original.ROBUST_SHA, repair_plan_sha256=original.PLAN_SHA,
        candidate_compiler_sha256=original.CANDIDATE_SHA, clock_hz=20000000, controller_step_ps=50000,
        qualification_audit_sha256=sha(directory / "qualification-audit.json"),
        qualification_firmware_sha256=sha(directory / "qualification-firmware.json"),
        program_sha256=programs["mcp"]["program_sha256"],
        fixture="Unchanged bus-isolated prefix then unchanged coupled peer at idle; no state reset"))
    (directory / "upstream").mkdir()
    for name in [s[0] for s in SOURCES.values()] + ["Linux-GPL-2.0.txt"]:
        shutil.copyfile(cache / name, directory / "upstream" / name)
    command = [sys.executable, str(ROOT / original.ROBUST / "native_gate.py"), "--inside",
        "--implementation", "ours", "--output", str(directory), "--source-cache", str(directory / "upstream")]
    save(directory / "command.json", dict(mode="existing_reviewer_container", argv=command))
    code = 2
    try:
        with (directory / "native-launcher.log").open("w") as log:
            code = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=1860).returncode
    finally:
        save(directory / "finish.json", dict(returncode=code, sources_unchanged=preserved(manifest)))
    if code or not preserved(manifest):
        raise RuntimeError("Native repair regression failed; inspect retained logs")
    from experiments.transaction_lifetime.reviewer_audit import audit_native
    audited = audit_native(directory)
    save(directory / "audit.json", audited)
    save(directory / "status.json", dict(status="passed", cases=84))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-cache", type=Path, required=True)
    args = parser.parse_args()
    directory = args.output.resolve()
    if not directory.is_relative_to(ROOT / "build"):
        parser.error("Output must be inside the reviewer build mount")
    directory.mkdir(exist_ok=False)
    programs = run_wire(directory / "qualification", "qualification", directory.parent)
    run_wire(directory / "lifetime", "lifetime", directory.parent)
    run_native(directory / "native", directory.parent, args.source_cache.resolve(), directory / "qualification", programs)
    from experiments.transaction_lifetime.viewer import generate as viewer
    from experiments.transaction_lifetime.reviewer_audit import audit_release
    viewer(directory)
    report = audit_release(directory)
    save(directory / "report.json", report)
    print(json.dumps({k: report[k] for k in ("status", "qualification_cases", "lifetime_cases", "native_cases", "firmware_words")}))


if __name__ == "__main__":
    main()
