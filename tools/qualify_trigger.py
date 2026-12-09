#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compile and check a register-trigger recipe using local, offline RTL simulation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.recipe_preflight.runner import INPUTS, normalize_recipe, parse_hex
from tools.hardware_profile import LEGACY, PROFILES, profile
from tools.recipe_source import check_recipe_source

RUNTIME = ("Dockerfile", "runtime-manifest.json", "install-runtime.py", "vvp-base-python.sh")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def validate_child_report(report, hardware_profile, engine, expected, **routing):
    if (report.get("hardware_profile") != hardware_profile or
            type(report.get("engine")) is not int or report["engine"] != engine):
        raise RuntimeError("Child report hardware profile/engine differs from request")
    if any(report.get(key) != value for key, value in routing.items()):
        raise RuntimeError("Child report pin routing differs from request")
    if report.get("status") != expected:
        raise RuntimeError("Exit status disagrees with the independent report")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--recipe", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True, help="Fresh evidence directory")
    p.add_argument("--candidate", type=Path, help="Check an existing instruction HEX instead of compiling")
    p.add_argument("--runtime-image", help="Reuse a local image with the pinned runtime manifest")
    p.add_argument("--fresh-runtime", action="store_true", help="Rebuild dependencies with --no-cache --pull")
    p.add_argument("--hardware-profile", choices=PROFILES, default=LEGACY)
    p.add_argument("--engine", type=int, default=0)
    p.add_argument("--pin-mapping", type=lambda s: tuple(map(int, s.split(","))))
    p.add_argument("--writable-mask", type=lambda s: int(s, 0))
    args = p.parse_args()
    output = None
    container = None
    docker = None
    try:
        from experiments.recipe_preflight.audit import route_contract
        profile(args.hardware_profile, args.engine, args.pin_mapping, args.writable_mask)
        routing = route_contract(args.hardware_profile, args.engine, args.pin_mapping, args.writable_mask)
        recipe = json.loads(args.recipe.read_text())
        normalize_recipe(recipe)
        candidate_bytes = args.candidate.read_bytes() if args.candidate is not None else None
        candidate_sha = hashlib.sha256(candidate_bytes).hexdigest() if candidate_bytes is not None else None
        if candidate_bytes is not None:
            parse_hex(candidate_bytes, args.hardware_profile)
        if args.runtime_image and args.fresh_runtime:
            raise ValueError("Choose --runtime-image or --fresh-runtime, not both")
        check_recipe_source(ROOT)
        socket = Path.home() / ".docker/run/docker.sock"
        if not socket.exists():
            socket = Path("/var/run/docker.sock")
        if not socket.exists():
            raise RuntimeError("Start a local Docker daemon; no remote Docker or SSH is used")
        docker = ["docker", "--host", "unix://" + str(socket)]
        subprocess.run(docker + ["info"], check=True, capture_output=True, timeout=30)
        directory = args.output.resolve()
        if any(c in str(directory) for c in (",", "\n", "\r")):
            raise ValueError("Evidence directory cannot contain a comma or newline")
        directory.mkdir(parents=True, exist_ok=False)
        output = directory
        source = output / "source-root"
        paths = list(INPUTS) + ["tools/qualify_trigger.py"] + ["demo/reviewer/" + n for n in RUNTIME]
        manifest = {}
        for name in paths:
            src, dst = ROOT / name, source / name
            if not src.is_file() or src.is_symlink():
                raise ValueError("Missing or nonregular input: " + name)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            manifest[name] = sha(src)
        save(output / "source-manifest.json", manifest)
        (output / "inputs").mkdir()
        (output / "run").mkdir()
        save(output / "inputs/requested-recipe.json", recipe)
        if args.candidate is not None:
            (output / "inputs/requested-candidate.hex").write_bytes(candidate_bytes)
        runtime_manifest = sha(source / "demo/reviewer/runtime-manifest.json")
        image_name = args.runtime_image or "protocol-recipe-preflight:" + runtime_manifest[:16]
        inspection = subprocess.run(docker + ["image", "inspect", image_name], capture_output=True, text=True)
        built = False
        if args.fresh_runtime or inspection.returncode:
            if args.runtime_image:
                raise ValueError("Requested local runtime image is unavailable")
            command = docker + ["build", "--platform", "linux/arm64", "-t", image_name]
            if args.fresh_runtime:
                command += ["--no-cache", "--pull"]
            command += [str(source / "demo/reviewer")]
            save(output / "runtime-build-command.json", command)
            print("Building the pinned local runtime; see runtime-build.log", flush=True)
            with (output / "runtime-build.log").open("w") as log:
                subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=1800)
            built = True
            inspection = subprocess.run(docker + ["image", "inspect", image_name], check=True, capture_output=True, text=True)
        metadata = json.loads(inspection.stdout)[0]
        if metadata["Os"] != "linux" or metadata["Architecture"] != "arm64":
            raise ValueError("This pinned runtime has only been qualified on Linux ARM64")
        image_id = metadata["Id"]
        checked = subprocess.run(docker + ["run", "--rm", "--network", "none", "--read-only", image_id,
                                           "cat", "/opt/reviewer/runtime-manifest.json"],
                                 capture_output=True, check=True, timeout=60)
        if hashlib.sha256(checked.stdout).hexdigest() != runtime_manifest:
            raise ValueError("Runtime manifest differs from the source pin")
        save(output / "runtime.json", dict(image_id=image_id, architecture=metadata["Architecture"],
             manifest_sha256=runtime_manifest, rebuilt=built, fresh_runtime=args.fresh_runtime,
             network_during_simulation="none", docker_endpoint="unix://" + str(socket)))
        # The source copy is the sole source mount. All execution uses its recorded bytes.
        container = "recipe-preflight-" + str(os.getpid()) + "-" + hashlib.sha256(str(output).encode()).hexdigest()[:10]
        command = docker + ["run", "--name", container, "--rm", "--network", "none", "--read-only",
                   "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "128",
                   "--memory", "2g", "--cpus", "2", "--tmpfs", "/tmp",
                   "--mount", f"type=bind,src={source},dst=/work,readonly",
                   "--mount", f"type=bind,src={output / 'inputs'},dst=/inputs,readonly",
                   "--mount", f"type=bind,src={output / 'run'},dst=/results",
                   image_id, "/usr/local/bin/python3", "-B", "/work/experiments/recipe_preflight/runner.py",
                   "--recipe", "/inputs/requested-recipe.json", "--output", "/results/result",
                   "--hardware-profile", args.hardware_profile, "--engine", str(args.engine)]
        if routing:
            command += ["--pin-mapping", ",".join(map(str, routing["pin_mapping"])), "--writable-mask", str(routing["writable_mask"])]
        if args.candidate is not None:
            command += ["--candidate", "/inputs/requested-candidate.hex"]
        save(output / "command.json", command)
        print("Checking 120 bus histories against actual RTL…", flush=True)
        with (output / "console.log").open("w") as log:
            run = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=600)
        container = None
        if not all(sha(source / name) == digest == sha(ROOT / name) for name, digest in manifest.items()):
            raise RuntimeError("Source changed during qualification")
        if json.loads((output / "inputs/requested-recipe.json").read_text()) != recipe:
            raise RuntimeError("Requested recipe changed during qualification")
        if candidate_sha is not None and sha(output / "inputs/requested-candidate.hex") != candidate_sha:
            raise RuntimeError("Requested candidate changed during qualification")
        if run.returncode not in (0, 1):
            raise RuntimeError("Qualification did not complete; inspect console.log and run/result/invalid.json")
        report = json.loads((output / "run/result/report.json").read_text())
        expected = "qualified" if run.returncode == 0 else "rejected"
        validate_child_report(report, args.hardware_profile, args.engine, expected, **routing)
        save(output / "completion.json", dict(hardware_profile=args.hardware_profile, engine=args.engine, **routing, status=expected, exit_code=run.returncode,
             report_sha256=sha(output / "run/result/report.json"), source_unchanged=True,
             requested_recipe=recipe, requested_candidate_sha256=candidate_sha, runtime_image=image_id))
        print(f"{expected.upper()}: {output / 'run/result/report.json'}")
        if expected == "qualified":
            print("Firmware: " + str(output / "run/result/qualified.hex"))
        else:
            failures = [case for case in report["cases"] if case["status"] != "qualified"]
            print(f"{len(failures)}/{report['cases_total']} histories failed; no qualified program issued.")
            first = failures[0]
            print("First failure: " + first["id"])
            print("Observed event edges (ps): " + str(first["event_rises_ps"]))
            print("Required event window (ps): " + str(first["expected_window_ps"]))
            print("A null window means that this history must not trigger.")
            print("Raw pins: " + str(output / "run/result/raw" / (first["id"] + ".csv")))
        return run.returncode
    except (Exception, KeyboardInterrupt) as error:
        if output is not None:
            save(output / "host-invalid.json", dict(status="invalid", error_type=type(error).__name__, reason=str(error)))
        print("INVALID: " + str(error), file=sys.stderr)
        return 2
    finally:
        if container and docker:
            subprocess.run(docker + ["rm", "--force", container], capture_output=True, timeout=30)


if __name__ == "__main__":
    sys.exit(main())
