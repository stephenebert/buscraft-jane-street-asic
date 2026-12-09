#!/usr/bin/env python3
"""Run the unchanged nine official CMOS5L prechecks on copied candidate inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CANDIDATE_SHA = "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c"
TOP = "tt_um_stephen_ebert_protocol"
CHECKS = ["KLayout pin label overlapping drawing", "KLayout SG13CMOS5L DRC", "KLayout zero area",
          "KLayout Checks", "Pin check", "Boundary check", "Layer check", "Cell name check", "Analog pin check"]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def inside(path):
    return str(Path("/work") / path.resolve().relative_to(ROOT))


def run(args):
    output, environment = args.output.resolve(), args.environment.resolve()
    require(output.parent == ROOT / "build" and output.name.startswith("reset-precheck-"), "Use a fresh build/reset-precheck-* directory")
    require(environment.parent == ROOT / "build" and environment.name.startswith("reset-precheck-"), "Unexpected environment directory")
    output.mkdir(exist_ok=False)
    started = time.monotonic()
    report = dict(schema="isolated-reset-official-precheck-v1", status="incomplete", candidate_promoted=False,
                  source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                  scope="Unmodified official nine CMOS5L layout prechecks using exact pinned prerequisite versions, native Linux ARM64.",
                  limitations=["Layout prechecks do not replace ASIC STA, mapped functional tests or silicon measurements.",
                               "Native ARM build differs from the hosted CI x86-64 runtime architecture."])
    save(output / "report.json", report)
    try:
        require((environment / "python-ready.json").is_file(), "Native Python environment not ready")
        baseline = json.loads((environment / "baseline.json").read_text())
        for name, h in baseline["tool_copy_sha256"].items():
            require(sha(environment / "tools" / name) == h, "Official source changed: " + name)
        shutil.copytree(environment / "tools", output / "tools", ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))
        source_sha = {}
        for name in ("run.py", "verify_environment.py", "run-in-container.sh", "README.md"):
            shutil.copyfile(HERE / name, output / name)
            source_sha[name] = sha(HERE / name)
        inputs = output / "input"
        inputs.mkdir()
        originals = {args.gds.resolve(): inputs / args.gds.name,
                     args.lef.resolve(): inputs / args.lef.name,
                     args.info.resolve(): inputs / "info.yaml",
                     args.provenance.resolve(): inputs / "physical-preparation.json"}
        require(args.gds.stem == args.lef.stem and args.gds.suffix == ".gds" and args.lef.suffix == ".lef", "GDS/LEF stem mismatch")
        physical_root = args.provenance.resolve().parent
        preparation = json.loads(args.provenance.read_text())
        require(preparation["input_sha256"]["input/project.v"] == CANDIDATE_SHA, "Physical flow candidate identity differs")
        require(preparation["fresh_synthesis"] is True and preparation["initial_state_imported"] is False
                and preparation["old_netlist_or_placement_imported"] is False, "Physical flow was not a fresh candidate synthesis")
        require(sha(physical_root / "input/project.v") == CANDIDATE_SHA, "Physical flow RTL snapshot differs")
        binding_scope = "final_export"
        if args.completed_views:
            binding_scope = "completed_stage63_views_final_export_identity_pending"
            manifest_path = args.completed_views.resolve()
            require(manifest_path.parent == physical_root, "Completed views manifest belongs to another flow")
            manifest = json.loads(manifest_path.read_text())
            require(manifest["candidate_top_sha256"] == CANDIDATE_SHA and manifest["no_final_directory_fabricated"] is True,
                    "Completed views candidate/scope mismatch")
            state_path = Path(manifest["state_path"]).resolve()
            require(state_path == physical_root / "runs/candidate/63-magic-drc/state_in.json", "Unexpected completed-stage state")
            require(sha(state_path) == manifest["state_sha256"], "Completed-stage state hash mismatch")
            state = json.loads(state_path.read_text())
            for kind, path in (("gds", args.gds), ("lef", args.lef)):
                item = manifest["items"][kind]
                state_relative = Path(state[kind]).relative_to("/output/runs/candidate")
                expected = (physical_root / "runs/candidate" / state_relative).resolve()
                require(path.resolve() == expected == Path(item["host_path"]).resolve(), "Completed " + kind + " path mismatch")
                require(path.name == TOP + "." + kind and item["container_path"] == state[kind], "Completed view top/state mismatch")
                require(sha(path) == item["sha256"], "Completed " + kind + " bytes differ")
            originals[manifest_path] = inputs / "completed-views.json"
            originals[state_path] = inputs / "state63.json"
            report["limitations"].append("Checks apply to completed stage63 GDS/LEF; final-export byte identity must be verified separately after the flow completes.")
        else:
            require(args.gds.resolve() == physical_root / "runs/candidate/final/gds" / (TOP + ".gds"), "GDS is outside the recorded candidate flow")
            require(args.lef.resolve() == physical_root / "runs/candidate/final/lef" / (TOP + ".lef"), "LEF is outside the recorded candidate flow")
        require(sha(args.info) == preparation["input_sha256"]["input/info.yaml"]
                == sha(physical_root / "input/info.yaml"), "Metadata differs from physical flow snapshot")
        hashes = {}
        for source, destination in originals.items():
            require(source.is_file() and source.stat().st_size, "Missing input: " + str(source))
            hashes[str(source)] = sha(source)
            shutil.copyfile(source, destination)
        report.update(input_sha256=hashes, input_copy_sha256={p.name: sha(p) for p in inputs.iterdir()},
                      physical_flow_binding=dict(root=str(physical_root), candidate_sha256=CANDIDATE_SHA,
                                                 fresh_synthesis=True, scope=binding_scope,
                                                 inputs_from_recorded_final_directory=args.completed_views is None),
                      runner_source_sha256=source_sha, official_tool_sha256=baseline["tool_copy_sha256"],
                      native_environment=str(environment), environment_build_sha256={p.name: sha(p) for p in
                          (environment / "bootstrap.sh", environment / "build-shell.nix", environment / "python-ready.json")},
                      wheel_sha256={p.name: sha(p) for p in sorted((environment / "wheels").glob("*.whl"))})
        command = ["docker", "exec", args.container, "bash", inside(output / "run-in-container.sh"),
                   inside(output), inside(environment), inside(inputs / args.gds.name)]
        report["command"] = command
        save(output / "report.json", report)
        with (output / "precheck.log").open("x") as stream:
            result = subprocess.run(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT)
        report["returncode"] = result.returncode
        require(result.returncode == 0, "Official precheck command failed; inspect preserved first log")
        result_xml = output / "tools/precheck/reports/results.xml"
        tree = ET.parse(result_xml)
        cases = tree.findall(".//testcase")
        require([case.get("name") for case in cases] == CHECKS, "Unexpected or missing official check names/order")
        require(not tree.findall(".//error") and not tree.findall(".//failure") and not tree.findall(".//skipped"), "Official check failed/skipped")
        require(all(sha(Path(name)) == h for name, h in hashes.items()), "Candidate input changed during official precheck")
        require(all(sha(inputs / name) == h for name, h in report["input_copy_sha256"].items()), "Checked input copy changed during official precheck")
        for name, h in baseline["tool_copy_sha256"].items():
            require(sha(output / "tools" / name) == h, "Official checker source changed: " + name)
        subprocess.run(["docker", "exec", args.container, "git", "-C", "/work/build/physical-closure-tools/pdk",
                        "diff", "--quiet", "HEAD", "--"], check=True)
        report.update(status="passed", input_and_checker_sources_unchanged=True,
                      pdk_tracked_files_clean_after=True,
                      checks=[dict(name=c.get("name"), seconds=c.get("time")) for c in cases],
                      environment=json.loads((output / "environment.json").read_text()),
                      artifact_sha256={str(p.relative_to(output)): sha(p) for p in sorted(output.rglob("*"))
                          if p.is_file() and p != output / "report.json"})
    except Exception as exc:
        report.update(status="failed", error=str(exc))
        raise
    finally:
        report["elapsed_seconds"] = time.monotonic() - started
        save(output / "report.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--gds", type=Path, required=True)
    parser.add_argument("--lef", type=Path, required=True)
    parser.add_argument("--info", type=Path, required=True)
    parser.add_argument("--provenance", type=Path, required=True)
    parser.add_argument("--completed-views", type=Path, help="Explicitly allow hash-bound completed stage63 views while final export is pending")
    parser.add_argument("--container", default="protocol-physical-closure")
    run(parser.parse_args())
