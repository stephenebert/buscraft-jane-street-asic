#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prepare a fresh local routing-candidate physical flow; never launch it.

Copy the qualified flex-v2 configuration byte for byte, bind passed functional
and mapping receipts to the candidate sources, and resolve the complete flow in
the pinned local image. No physical constraint or flow step may change. The
printed flow command begins at synthesis and imports no earlier design state.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import glob
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = (Path("/output") if sys.argv[1:] == ["--container-preflight"]
        else Path(__file__).resolve().parents[2])
IMAGE = "sha256:d109140b8f17fc54f4fca998beb8124f4949404ec52e339eebd2250854a18b5a"
TT_REVISION = "f6bf5c587fba4a4a8abd4c0a03234fccfbf6e61e"
PDK_REVISION = "2bbec755dc67ca3db0261c3d6163e15735d66710"
OPENROAD_REVISION = "dcf36133a369abc8f3c5e5738cd4d82e4903c0e0"
TOP = "tt_um_stephen_ebert_flex"
RTL = ("src/flex_core.v", "experiments/pin_routing/rtl/flex_loader.v",
       "experiments/pin_routing/rtl/flex_top.v")
PLAN = "experiments/pin_routing/plan.md"
BASELINE = "b352ee58c043d0c8842faf3f10698f24f0f1e8c2"
QUALIFIED = {
    "input/config.json": "317d0bdf76e0ee67a67e96e410b66f3bd86284a7808f75d8c97448e6224492d0",
    "preflight.json": "c528c0472de882c4eb21e394192e83b556e3252d108cf52f2ad3710586a8980e",
    "runs/candidate/resolved.json": "5a6df2571df6cd4e0b5478989d1b2d19821c63b4127220eae5908e7a0ecc1f81",
}


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def regular(directory, relative):
    relative = Path(relative)
    require(not relative.is_absolute() and ".." not in relative.parts,
            "unsafe evidence path: " + str(relative))
    path = directory / relative
    require(path.is_file() and not path.is_symlink() and directory in path.resolve().parents,
            "missing or escaping evidence: " + str(path))
    return path


def validate_receipts(mapping_path, host_path, public_path, controls_path, hazard_path):
    """Bind the actual source and retained outputs, not just passing labels."""
    bound = {}

    def bind(path, digest, label):
        require(path.is_file() and not path.is_symlink() and sha(path) == digest,
                "changed receipt evidence: " + str(path))
        bound[label] = path

    mapping, host, public, controls, hazard = map(read,
        (mapping_path, host_path, public_path, controls_path, hazard_path))
    require(mapping.get("schema") == "pin-routing-preliminary-mapping-v1" and
            mapping.get("status") == "screen_passed" and
            mapping.get("baseline_commit") == BASELINE,
            "mapping screen did not pass for the declared baseline")
    for name, digest in mapping["artifacts"].items():
        bind(regular(mapping_path.parent, name), digest, "mapping/" + name)
    for source in RTL:
        key = "source/candidate/" + source
        require(mapping["artifacts"].get(key) == sha(ROOT / source),
                "mapping candidate source differs: " + source)
    require(mapping["artifacts"].get("support/" + PLAN) == sha(ROOT / PLAN),
            "mapping experiment plan differs")
    for label, report, receipt in (("host", host, host_path), ("public", public, public_path)):
        expected = ("pin-routing-host-check-v1" if label == "host" else
                    "configurable-pin-routing-public-ports-v1")
        require(report.get("schema") == expected and report.get("status") == "pass" and
                report.get("inputs_unchanged") is True,
                label + " check did not pass with unchanged inputs")
        normalized = {}
        for source, digest in report["source_hashes"].items():
            path = Path(source)
            path = path if path.is_absolute() else ROOT / path
            require(ROOT in path.resolve().parents, "source is outside the repository")
            relative = str(path.relative_to(ROOT))
            bind(path, digest, label + "/current-source/" + relative)
            normalized[relative] = digest
            snapshot = (Path(report["source_snapshots"][source]) if label == "public"
                        else receipt.parent / "source" / relative)
            bind(snapshot, digest, label + "/source/" + relative)
        require(all(normalized.get(source) == sha(ROOT / source) for source in (*RTL, PLAN)),
                label + " check is not bound to every candidate source and the plan")
        if label == "host":
            require(report.get("worker_returncode") == 0 and
                    report.get("executed_from_snapshots") is True,
                    "host execution is not a successful snapshot run")
            bind(receipt.parent / "public-pins/result.json", report["result_sha256"],
                 "host/public-pins/result.json")
            bind(receipt.parent / "host.vvp", report["executable_sha256"], "host/host.vvp")
        else:
            require(report.get("compiled_from_snapshots") is True and
                    report.get("input_mappings") == 64 and report.get("output_mappings") == 64 and
                    report.get("levels_per_mapping") == 2,
                    "public test omitted the declared routing matrix")
            for name, digest in report["evidence_hashes"].items():
                bind(regular(receipt.parent, name), digest, "public/" + name)
    require(controls.get("schema") == "pin-routing-compatibility-and-controls-v1" and
            controls.get("status") == "pass" and controls.get("inputs_unchanged") is True and
            controls.get("baseline_files_unchanged") is True,
            "compatibility/negative controls did not pass with unchanged sources")
    for name, digest in {**controls["source_hashes"], **controls["compatibility_source_hashes"]}.items():
        bind(ROOT / name, digest, "controls/current-source/" + name)
    require(all(controls["source_hashes"].get(name) == sha(ROOT / name) for name in (*RTL, PLAN)),
            "controls did not test the current candidate and plan")
    compatibility = controls["compatibility"]
    require(compatibility == read(controls_path.parent / "compatibility/report.json") and
            compatibility.get("status") == "pass" and compatibility.get("directed_cases") == 32 and
            compatibility.get("inputs_unchanged") is True,
            "retained default-route compatibility did not pass")
    require((controls_path.parent / "candidate.v").read_text() ==
            "\n".join((ROOT / name).read_text() for name in RTL),
            "compatibility combined RTL differs from the actual candidate")
    bound["controls/compatibility/report.json"] = controls_path.parent / "compatibility/report.json"
    for index, (source, digest) in enumerate(compatibility["source_hashes"].items()):
        bind(Path(source), digest, "controls/compatibility/source/%02d-%s" % (index, Path(source).name))
        bind(Path(compatibility["source_snapshots"][source]), digest,
             "controls/compatibility/snapshots/%02d-%s" % (index, Path(source).name))
    mutations = {entry["name"]: entry for entry in controls["controls"]}
    require(set(mutations) == {"ownership_validation_disabled", "ownership_mask_disabled"} and
            len(controls["controls"]) == 2, "missing or duplicate negative control")
    for name, control in mutations.items():
        require(control.get("rejected") is True, "negative control was not rejected")
        directory = controls_path.parent / name
        bind(directory / "rtl/flex_top.v", control["mutated_top_sha256"], "controls/" + name + "/top.v")
        bind(directory / "run/report.json", control["report_sha256"], "controls/" + name + "/report.json")
        require(read(directory / "run/report.json").get("status") == "fail" and
                control["marker"] in (directory / "run/simulation.log").read_text(),
                "negative control lacks its expected behavioral failure")
        bound["controls/" + name + "/simulation.log"] = directory / "run/simulation.log"
    # The structural hazard check has its own report and source-bound evidence;
    # it is a required gate, separate from ideal-clock functional simulation.
    require(hazard.get("schema") == "pin-routing-output-cone-check-v1" and
            hazard.get("status") == "pass" and hazard.get("inputs_unchanged") is True and
            hazard.get("old_counterexample_observed") is True and
            hazard.get("binary_route_bits_in_output_cone") is False and
            hazard.get("unrelated_ownership_columns_in_output_cone") is False and
            len(hazard.get("output_cones", [])) == 16 and
            hazard.get("sat_proofs") == [dict(logical_owner=i, all_physical_pins=True, status="pass")
                                        for i in range(8)],
            "structural routing check did not pass its declared counterexample and output-cone checks")
    normalized = {}
    for source, digest in hazard["source_hashes"].items():
        path = Path(source)
        path = path if path.is_absolute() else ROOT / path
        require(ROOT in path.resolve().parents, "hazard source is outside repository")
        relative = str(path.relative_to(ROOT))
        bind(path, digest, "hazard/current-source/" + relative)
        normalized[relative] = digest
    # This isolated output-cone check uses top/loader; unchanged core RTL is
    # instead bound by the full functional, host, mapping and compatibility runs.
    require(all(normalized.get(source) == sha(ROOT / source) for source in (*RTL[1:], PLAN)),
            "structural hazard check is not bound to candidate router, loader and plan")
    for name, digest in hazard["artifacts"].items():
        bind(regular(hazard_path.parent, name), digest, "hazard/" + name)
    require(all("SAT proof finished - no model found: SUCCESS!" in
                (hazard_path.parent / ("prove-%d.log" % i)).read_text() for i in range(8)) and
            "PASS original_counterexample_and_registered_owner_transition" in
            (hazard_path.parent / "counterexample.log").read_text(),
            "retained structural execution logs omit required results")
    for label, path in (("mapping", mapping_path), ("host", host_path), ("public", public_path),
                        ("controls", controls_path), ("hazard", hazard_path)):
        bound[label + "/report.json"] = path
    return bound


def preflight():
    """Container entry: resolve configuration only; do not execute a flow."""
    import librelane
    from librelane.config import Config
    from librelane.flows import Flow

    output, inputs = Path("/output"), Path("/input")
    config_path = str(inputs / "config.json")
    meta = Config.get_meta(config_path)
    flow = Flow.factory.get(meta.flow).Substitute(meta.substituting_steps)
    resolved, _ = Config.load(config_path, flow.get_all_config_variables(flow),
        pdk_root="/assets/pdk", pdk="ihp-sg13cmos5l", design_dir="/output")
    new, old = json.loads(resolved.dumps()), read(inputs / "qualified-resolved.json")
    scripts = str(Path(librelane.__file__).parent / "scripts")

    def normalized(value):
        if isinstance(value, dict):
            return {key: normalized(item) for key, item in value.items()}
        if isinstance(value, list):
            return [normalized(item) for item in value]
        if isinstance(value, str):
            # Identical mount points are deliberate. Only an equivalent Nix
            # installation prefix may differ; every script is checked by hash.
            return re.sub(r"/nix/store/[^/]+/lib/python[^/]+/site-packages/librelane/scripts",
                          scripts, value)
        return value

    old, new = normalized(old), normalized(new)
    changes = {key: {"before": old.get(key), "after": new.get(key)}
               for key in set(old) | set(new) if old.get(key) != new.get(key)}
    prior = read(inputs / "qualified-preflight.json")
    steps = [step.id for step in flow.Steps]
    files = {}

    def collect(value):
        if isinstance(value, dict):
            for item in value.values():
                collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)
        elif isinstance(value, str) and value.startswith("/"):
            for match in glob.glob(value):
                if Path(match).is_file():
                    files[match] = sha(match)

    collect(new)
    prior_files = {normalized(path): digest for path, digest in prior["resolved_file_sha256"].items()}
    changed_files = {path: {"before": prior_files.get(path), "after": files.get(path)}
                     for path in set(prior_files) | set(files) if prior_files.get(path) != files.get(path)}
    allowed_files = {"/input/flex_loader.v", "/input/flex_top.v"}
    version = subprocess.check_output(["python3", "-m", "librelane", "--version"], text=True).strip()
    openroad = subprocess.check_output(["openroad", "-version"], text=True).strip()
    errors = []
    if changes:
        errors.append("resolved physical settings differ from the qualified design")
    if steps != prior["steps"] or len(steps) != 80:
        errors.append("physical flow step sequence differs")
    if set(changed_files) != allowed_files:
        errors.append("resolved physical input changes are not exactly loader and top RTL")
    if sha(inputs / "config.json") != QUALIFIED["input/config.json"]:
        errors.append("merged physical configuration bytes differ")
    if (new["DESIGN_NAME"] != TOP or new["CLOCK_PERIOD"] != 50 or
            new["DIE_AREA"] != [0, 0, 1289.28, 710.64] or
            new["VERILOG_FILES"] != ["/input/" + Path(name).name for name in RTL]):
        errors.append("changed top, clock, die or source selection")
    if not version.startswith("LibreLane v3.1.0.dev3") or openroad != OPENROAD_REVISION:
        errors.append("unexpected physical runtime version")
    report = {"schema": "pin-routing-physical-preflight-v1",
        "status": "failed" if errors else "passed", "errors": errors,
        "resolved_config_changes": changes, "resolved_file_changes": changed_files,
        "steps": steps, "resolved_file_sha256": files, "librelane": version,
        "openroad": openroad, "config_sha256": sha(config_path),
        "fresh_synthesis_required": True, "initial_state_imported": False,
        "physical_steps_executed": False}
    save(output / "preflight-resolved.json", new)
    save(output / "preflight.json", report)
    require(not errors, "; ".join(errors))
    print(json.dumps({"status": "passed", "steps": len(steps),
        "resolved_config_changes": changes, "physical_steps_executed": False}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path)
    parser.add_argument("--qualified", type=Path, default=ROOT / "build/flexibility-physical-05")
    parser.add_argument("--mapping", required=True, type=Path)
    parser.add_argument("--host-check", required=True, type=Path)
    parser.add_argument("--public-check", required=True, type=Path)
    parser.add_argument("--controls", required=True, type=Path)
    parser.add_argument("--hazard-check", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--docker-socket", type=Path, default=Path.home() / ".docker/run/docker.sock")
    args = parser.parse_args()
    assets = args.assets
    if assets is None:
        assets = next((parent for parent in (ROOT, *ROOT.parents)
                       if (parent / "build/physical-closure-tools/pdk").is_dir()), None)
    require(assets is not None, "cached physical assets unavailable; supply --assets")
    assets, qualified, output = assets.resolve(), args.qualified.resolve(), args.output.resolve()
    require(ROOT / "build" in output.parents and not output.exists(),
            "output must be a fresh directory under repository build/")
    for name, digest in QUALIFIED.items():
        require(sha(qualified / name) == digest, "qualified physical input changed: " + name)
    bound = validate_receipts(args.mapping.resolve(), args.host_check.resolve(), args.public_check.resolve(),
                             args.controls.resolve(), args.hazard_check.resolve())
    pdk, tt = assets / "build/physical-closure-tools/pdk", assets / "build/tt-support-tools"
    socket = args.docker_socket.resolve()
    require(socket.is_socket(), "local Docker Desktop socket unavailable")
    docker = ["docker", "--host", "unix://" + str(socket)]
    revision = subprocess.check_output(["git", "-C", str(tt), "rev-parse", "HEAD"], text=True).strip()
    require(revision == TT_REVISION and not subprocess.check_output(
        ["git", "-C", str(tt), "status", "--porcelain"], text=True), "unqualified Tiny Tapeout checkout")
    pdk_source = pdk / "ihp-sg13cmos5l/SOURCES"
    require(pdk_source.read_text().strip() == "IHP-Open-PDK " + PDK_REVISION, "unexpected PDK source")
    image = json.loads(subprocess.check_output(docker + ["image", "inspect", IMAGE], text=True))[0]
    require(image["Id"] == IMAGE and image["Architecture"] == "arm64", "unexpected physical image")
    output.mkdir(parents=True)
    inputs = output / "input"
    inputs.mkdir()
    records = []

    def copy(source, relative):
        target = inputs / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        digest = sha(source)
        shutil.copyfile(source, target)
        require(digest == sha(source) == sha(target), "input changed during snapshot")
        target.chmod(0o444)
        records.append({"original": str(source), "snapshot": str(target), "sha256": digest})

    copy(Path(__file__).resolve(), "physical.py")
    copy(qualified / "input/config.json", "config.json")
    copy(qualified / "runs/candidate/resolved.json", "qualified-resolved.json")
    copy(qualified / "preflight.json", "qualified-preflight.json")
    copy(ROOT / PLAN, "plan.md")
    copy(pdk_source, "PDK-SOURCES")
    for source in RTL:
        copy(ROOT / source, Path(source).name)
    for name, path in sorted(bound.items()):
        copy(path, "evidence/" + name)
    save(output / "image-inspect.json", image)
    common = docker + ["run", "--pull", "never", "--network", "none",
        "--mount", "type=bind,source=" + str(pdk) + ",target=/assets/pdk,readonly",
        "--mount", "type=bind,source=" + str(tt) + ",target=/assets/tt,readonly",
        "--mount", "type=bind,source=" + str(output) + ",target=/output",
        "--mount", "type=bind,source=" + str(inputs) + ",target=/input,readonly",
        "--mount", "type=bind,source=" + str(inputs) + ",target=/output/input,readonly",
        "--workdir", "/output", "--entrypoint", "python3"]
    name = "pin-routing-physical-" + hashlib.sha256(str(output).encode()).hexdigest()[:12]
    preflight_command = common + ["--rm", "--name", name + "-preflight", IMAGE,
                                  "/input/physical.py", "--container-preflight"]
    flow_command = common + ["--name", name, IMAGE, "-m", "librelane", "--manual-pdk",
        "--pdk-root", "/assets/pdk", "--pdk", "ihp-sg13cmos5l", "--design-dir", "/output",
        "--run-tag", "candidate", "--jobs", "4", "--condensed", "/input/config.json"]
    preparation = {"schema": "pin-routing-physical-preparation-v1",
        "status": "prepared_pending_preflight", "prepared_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": BASELINE, "image": IMAGE, "tt_revision": revision, "pdk_revision": PDK_REVISION,
        "input_files": records, "config_sha256": sha(inputs / "config.json"),
        "candidate_rtl_sha256": {source: sha(ROOT / source) for source in RTL},
        "preflight_command": preflight_command, "flow_command": flow_command,
        "fresh_synthesis": True, "initial_state_imported": False,
        "electrical_and_acceptance_limits_changed": False, "network": "none", "physical_run_started": False,
        "limits": ["Preparation and configuration resolution only; no physical flow executed.",
            "A passed resource screen and digital tests do not qualify physical timing or manufactured silicon.",
            "Run the emitted command only after separate deliberate authorization; it never imports earlier flow state.",
            "Qualified flex-v2 artifacts are comparison inputs only, not physical results for this candidate."]}
    save(output / "preparation.json", preparation)
    with (output / "preflight.log").open("w") as stream:
        process = subprocess.run(preflight_command, stdout=stream, stderr=subprocess.STDOUT)
    preparation["preflight_returncode"] = process.returncode
    preparation["status"] = "prepared_and_preflight_passed" if process.returncode == 0 else "preflight_failed"
    save(output / "preparation.json", preparation)
    require(process.returncode == 0, "preflight failed; inspect retained " + str(output / "preflight.log"))
    for record in records:
        require(sha(record["original"]) == sha(record["snapshot"]) == record["sha256"],
                "input changed during preparation; preserve this attempt and prepare again")
    print(json.dumps({"status": preparation["status"], "physical_run_started": False,
                      "preparation": str(output / "preparation.json"), "flow_command": flow_command}, indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["--container-preflight"]:
        preflight()
    else:
        main()
