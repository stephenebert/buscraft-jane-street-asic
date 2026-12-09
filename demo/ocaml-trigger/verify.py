#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the OCaml client and retain fresh RTL pass/rejection evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.recipe_preflight.runner import normalize_recipe
from experiments.robust_trigger.program import firmware as old_firmware

RECIPE = dict(address=0x20, pointer=0x0e, data_byte=1, fall_in_byte=3)
CLIENT = ("trigger.mli", "trigger.ml", "example.ml", "verify.py")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ocamlc", default="ocamlc")
    parser.add_argument("--runtime-image", help="Reuse a local, manifest-matched simulator image")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--hardware-profile", choices=("legacy-v1", "flex-v2", "flex-v3"), default="legacy-v1")
    parser.add_argument("--engine", type=int, default=0)
    parser.add_argument("--pin-mapping", type=lambda s: tuple(map(int, s.split(","))))
    parser.add_argument("--writable-mask", type=lambda s: int(s, 0))
    args = parser.parse_args()
    from experiments.recipe_preflight.audit import route_contract
    routing = route_contract(args.hardware_profile, args.engine, args.pin_mapping, args.writable_mask)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    commands = []

    def run(command, label, cwd=ROOT):
        command = [str(v) for v in command]
        with (output / (label + ".log")).open("w") as log:
            process = subprocess.run(command, cwd=cwd, stdout=log,
                                     stderr=subprocess.STDOUT, timeout=2400)
        commands.append(dict(argv=command, cwd=str(cwd), exit_code=process.returncode,
                             log=label + ".log"))
        save(output / "commands.json", commands)
        return process.returncode

    try:
        compiler = shutil.which(args.ocamlc)
        require(compiler is not None, "OCaml compiler unavailable; see README")
        compiler = str(Path(compiler).resolve())
        version = subprocess.check_output([compiler, "-version"], text=True).strip()
        client = output / "client"
        client.mkdir()
        source_hashes = {}
        for name in CLIENT:
            source = ROOT / "demo/ocaml-trigger" / name
            shutil.copyfile(source, client / name)
            source_hashes[name] = sha(source)
        require(run([compiler, "-w", "+a", "-c", "trigger.mli"], "compile-interface", client) == 0,
                "Interface compilation failed")
        require(run([compiler, "-w", "+a", "-c", "trigger.ml"], "compile-client", client) == 0,
                "Client compilation failed")
        require(run([compiler, "-w", "+a", "unix.cma", "trigger.cmo", "example.ml",
                     "-o", "qualify-trigger"], "compile-example", client) == 0,
                "Example compilation failed")

        old_words = old_firmware(normalize_recipe(RECIPE)).words
        candidate = output / "old-short-read.hex"
        candidate.write_text("".join(f"{word:04x}\n" for word in old_words))
        base = [client / "qualify-trigger", "--root", ROOT, "--python", sys.executable,
                "--hardware-profile", args.hardware_profile, "--engine", str(args.engine)]
        if routing:
            base += ["--pin-mapping", ",".join(map(str, routing["pin_mapping"])), "--writable-mask", str(routing["writable_mask"])]
        if args.runtime_image:
            base += ["--runtime-image", args.runtime_image]
        reports = {}
        for name, expected_exit, expected_passed, words in (
                ("repaired", 0, 120, 64), ("old-short-read", 1, 96, 61)):
            command = base + ["--output", output / name]
            if name == "old-short-read":
                command += ["--candidate", candidate]
            require(run(command, name) == expected_exit, f"Wrong exit status for {name}")
            packet = output / name / "run/result"
            report = json.loads((packet / "report.json").read_text())
            require(report["hardware_profile"] == args.hardware_profile and report["engine"] == args.engine,
                    "Checker used a different hardware profile/engine")
            require(all(report.get(key) == value for key, value in routing.items()), "Checker used different physical routing")
            require(report["expected_recipe"] == normalize_recipe(RECIPE), "Requested recipe changed")
            require(report["status"] == ("qualified" if expected_exit == 0 else "rejected")
                    and report["failed_cases"] == 120 - expected_passed,
                    f"Unexpected verdict for {name}")
            require(report["cases_total"] == 120 and report["passed_cases"] == expected_passed
                    and report["program_words"] == words, f"Unexpected result for {name}")
            require((packet / "qualified.hex").exists() == (expected_exit == 0),
                    "Rejected program exported as qualified, or qualified output missing")
            cases = {c["id"]: c for c in report["cases"]}
            target = cases["lifetime-full_target-h5000000-p0"]
            short = cases["lifetime-short_unrelated_stop-h5000000-p0"]
            require(target["status"] == "qualified" and len(target["event_rises_ps"]) == 1,
                    "Full target read must produce one qualified event")
            require(short["expected_window_ps"] is None, "Short-read control must forbid an event")
            require(len(short["event_rises_ps"]) == (0 if expected_exit == 0 else 1),
                    "Short-read event observation changed")
            reports[name] = dict(status=report["status"], passed=report["passed_cases"],
                total=report["cases_total"], program_words=report["program_words"],
                candidate_sha256=sha(packet / "candidate.hex"), report_sha256=sha(packet / "report.json"),
                runtime=json.loads((output / name / "runtime.json").read_text()),
                selected_cases=[target, short])

        # Client-facing error handling: invalid input and evidence-directory reuse
        # must not be mistaken for a behavioral rejection or modify the prior run.
        require(run(base + ["--output", output / "invalid-address", "--address", "128"],
                    "invalid-address") == 2, "Invalid address was not refused")
        require(not (output / "invalid-address").exists(), "Invalid address launched checker")
        completion = output / "repaired/completion.json"
        before = sha(completion)
        require(run(base + ["--output", output / "repaired"], "existing-output") == 2,
                "Existing evidence directory was not refused")
        require(sha(completion) == before, "Existing evidence changed")
        require(all(sha(ROOT / "demo/ocaml-trigger" / n) == h == sha(client / n)
                    for n, h in source_hashes.items()), "Client source changed during verification")
        save(output / "receipt.json", dict(schema="ocaml-trigger-example-v1", status="passed",
             hardware_profile=args.hardware_profile, engine=args.engine, **routing,
             recipe=RECIPE, compiler=dict(version=version, path=compiler, sha256=sha(compiler)),
             source_head=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
             client_source_sha256=source_hashes, executable_sha256=sha(client / "qualify-trigger"),
             commands_sha256=sha(output / "commands.json"), reports=reports,
             invalid_controls={"address_128": 2, "existing_output": 2},
             scope="Host integration over the existing checker; fresh RTL executions, not physical hardware, human productivity or new verification technique."))
        print("PASS: OCaml client; repaired 120/120; old firmware 96/120 and rejected; two invalid controls.")
        print(output / "receipt.json")
        return 0
    except Exception as error:
        save(output / "invalid.json", dict(status="invalid", reason=str(error)))
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
