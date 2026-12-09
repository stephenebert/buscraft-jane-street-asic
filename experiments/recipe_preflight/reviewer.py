#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reproduce the recipe checker inside the existing offline reviewer container.

No historical run is copied and no nested Docker process is launched. The four
already published adaptation recipes are regression examples, not another AI
operator trial. All eight candidates exercise the unchanged 120-case checker.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.recipe_preflight.runner import INPUTS, normalize_recipe, save, sha

HERE = "experiments/recipe_preflight/"
SOURCES = (*INPUTS, HERE + "adaptation_tasks.json", HERE + "reviewer.py",
           HERE + "reviewer_audit.py", HERE + "viewer.py")
CALIBRATION = dict(address=32, pointer=14, data_byte=1, fall_in_byte=3)


def control_code(module):
    return ("import json,sys;sys.path.insert(0,sys.argv[1]);from " + module +
            " import firmware;print(json.dumps(firmware(json.loads(sys.argv[2])).words))")


def prepare(directory, aggregate):
    images = json.loads((aggregate / "container-image.json").read_text())
    configs = json.loads((aggregate / "container-config.json").read_text())
    if len(images) != 1 or len(configs) != 1 or images[0]["Id"] != configs[0]["Image"]:
        raise ValueError("Unbound reviewer image/configuration")
    image = images[0]
    save(directory / "image.json", image)
    shutil.copyfile(aggregate / "container-config.json", directory / "container-config.json")
    save(directory / "runtime.json", {key: image[key] for key in ("Id", "Os", "Architecture", "Created")})
    save(directory / "runtime-binding.json", dict(mode="existing_readonly_reviewer_container",
         source_container_path=str(ROOT), output_container_path=str(directory), image_id=image["Id"],
         config_sha256=sha(directory / "container-config.json")))
    hashes = {}
    for name in SOURCES:
        source, target = ROOT / name, directory / "source" / name
        if source.is_symlink() or not source.is_file():
            raise ValueError("Missing or nonregular reviewer source: " + name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        hashes[name] = sha(source)
    save(directory / "source-manifest.json", hashes)
    return hashes


def controls(directory):
    target = directory / "controls"
    target.mkdir()
    for name, module, recipe in (
            ("original_short_read", "experiments.robust_trigger.program", CALIBRATION),
            ("wrong_pointer", "experiments.transaction_lifetime.program", dict(CALIBRATION, pointer=15))):
        command = [sys.executable, "-B", "-I", "-c", control_code(module),
                   str(directory / "source"), json.dumps(normalize_recipe(recipe))]
        save(target / (name + "-command.json"), command)
        result = subprocess.run(command, capture_output=True, text=True,
                                timeout=60, cwd=directory / "source")
        (target / (name + "-compiler.log")).write_text(result.stdout + result.stderr)
        if result.returncode:
            raise RuntimeError("Control compilation failed: " + name)
        words = json.loads(result.stdout)
        (target / (name + ".hex")).write_text("".join(f"{word:04x}\n" for word in words))


def execute(directory, hardware_profile="legacy-v1", engine=0, pin_mapping=None, writable_mask=None):
    from tools.hardware_profile import profile
    from experiments.recipe_preflight.audit import route_contract
    profile(hardware_profile, engine, pin_mapping, writable_mask)
    routing = route_contract(hardware_profile, engine, pin_mapping, writable_mask)
    directory = Path(directory).resolve()
    if not directory.is_relative_to(ROOT / "build"):
        raise ValueError("Output must be inside the reviewer build mount")
    directory.mkdir(exist_ok=False)
    manifest = prepare(directory, directory.parent)
    save(directory / "hardware.json", dict(hardware_profile=hardware_profile, engine=engine, **routing))
    from experiments.recipe_preflight.reviewer_audit import runtime
    runtime(directory)
    tasks = json.loads((directory / "source" / HERE / "adaptation_tasks.json").read_text())["tasks"]
    requests = [dict(id=t["id"], recipe=t["expected_recipe"], expected_status="qualified",
                     origin="compiled", title=t["title"]) for t in tasks]
    requests += [dict(id="calibration", recipe=CALIBRATION, expected_status="qualified",
                      origin="compiled", title="Current MCP trigger calibration"),
                 dict(id="external_repaired", recipe=CALIBRATION, expected_status="qualified",
                      origin="external_hex", title="The same repaired image supplied as HEX"),
                 dict(id="original_short_read", recipe=CALIBRATION, expected_status="rejected",
                      origin="external_hex", title="Known original short-read defect"),
                 dict(id="wrong_pointer", recipe=CALIBRATION, expected_status="rejected",
                      origin="external_hex", title="Deliberately stale pointer configuration")]
    save(directory / "requests.json", requests)
    (directory / "requests").mkdir()
    controls(directory)
    runs = directory / "runs"
    runs.mkdir()
    launches = []
    for request in requests:
        name = request["id"]
        recipe_path = directory / "requests" / (name + ".json")
        save(recipe_path, request["recipe"])
        command = [sys.executable, "-B", str(ROOT / HERE / "runner.py"),
                   "--recipe", str(recipe_path), "--output", str(runs / name),
                   "--hardware-profile", hardware_profile, "--engine", str(engine)]
        if routing:
            command += ["--pin-mapping", ",".join(map(str, routing["pin_mapping"])), "--writable-mask", str(routing["writable_mask"])]
        if request["origin"] == "external_hex":
            candidate = runs / "calibration/candidate.hex" if name == "external_repaired" else directory / "controls" / (name + ".hex")
            command += ["--candidate", str(candidate)]
        launch = dict(id=name, argv=command, expected_returncode=0 if request["expected_status"] == "qualified" else 1)
        launches.append(launch)
        save(directory / "launches.json", launches)
        with (directory / (name + "-launcher.log")).open("w") as log:
            result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=600)
        launch["returncode"] = result.returncode
        save(directory / "launches.json", launches)
        if result.returncode != launch["expected_returncode"]:
            raise RuntimeError("Unexpected recipe checker outcome: " + name)
    if any(sha(ROOT / name) != digest or sha(directory / "source" / name) != digest for name, digest in manifest.items()):
        raise RuntimeError("Source changed during recipe chapter")
    save(directory / "execution.json", dict(status="complete", source_unchanged=True,
         run_ids=[r["id"] for r in requests], cases_per_run=120, simulated_cases=960,
         requests_sha256=sha(directory / "requests.json"), launches_sha256=sha(directory / "launches.json")))
    from experiments.recipe_preflight.reviewer_audit import audit_release
    report = audit_release(directory, check_viewer=False)
    save(directory / "audit.json", report)
    from experiments.recipe_preflight.viewer import generate
    generate(directory)
    report = audit_release(directory)
    save(directory / "report.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--hardware-profile", choices=("legacy-v1", "flex-v2", "flex-v3"), default="legacy-v1")
    parser.add_argument("--engine", type=int, default=0)
    parser.add_argument("--pin-mapping", type=lambda s: tuple(map(int, s.split(","))))
    parser.add_argument("--writable-mask", type=lambda s: int(s, 0))
    args = parser.parse_args()
    report = execute(args.output, args.hardware_profile, args.engine, args.pin_mapping, args.writable_mask)
    print(json.dumps({key: report[key] for key in ("status", "qualified_recipes", "negative_controls_rejected", "simulated_cases")}))


if __name__ == "__main__":
    main()
