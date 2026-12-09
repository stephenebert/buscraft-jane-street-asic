#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the frozen 112-case public-port qualification on one mapped netlist.

The original bench and host-loaded programs are copied without modification.
Only that bench, the supplied flattened mapped netlist and two pinned PDK
functional cell-model files are compiled. Every raw CSV must be byte-identical
to the independently audited RTL reference. This is a bounded zero-delay
functional check, not formal equivalence, timing closure or silicon evidence.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

ROOT = Path("/work") if "--inside" in sys.argv else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
IMAGE = "sha256:2865102e90dd6dcb7295bb74f0a0d6f486e33621f386987c1ffb97dad970e80f"
AUDITOR_SHA = "76af838959280c82987e9ab11c2e5608d315600a65f241bc0c7e15ddfd103cba"
PDK_REVISION = "2bbec755dc67ca3db0261c3d6163e15735d66710"
PDK_LICENSE_SHA = "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"
PDK_FILES = {
    "sg13cmos5l_stdcell.v": "b0adbc84c8f78feb01c3d8d9d55e9818ee6502347d336f3a1f846e6a5d64e0a2",
    "sg13cmos5l_udp.v": "5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055",
}
REFERENCES = {
    "ours": {
        "directory": "build/robust-trigger-ours-03",
        "audit": "build/robust-trigger-independent-03/ours-audit.json",
        "top": "tt_um_stephen_ebert_protocol",
        "bench_sha256": "e26f6275a041d793e16b6b4c9707215d35cfa62b94ba3bbca65113c26931f0cb",
        "observations_sha256": "087232728a04c189151d96400ad8753e40cabe8a9e786bdd718544b122cc2165",
    },
    "tempo": {
        "directory": "build/robust-trigger-tempo-qual-03",
        "audit": "build/robust-trigger-independent-03/tempo-audit.json",
        "top": "tt_um_protocol_emulator",
        "bench_sha256": "d31d1d186346447b84647b23599ab52077cf70cf2ef16a6010e7cb004f90d052",
        "observations_sha256": "1e7589e65f6f460d0eededc3d57d8cd5020a179162d6060e850f282b55924cde",
    },
}
COMPILED = ["/fixture/bench.v", "/compiled/netlist.v",
            "/compiled/sg13cmos5l_stdcell.v", "/compiled/sg13cmos5l_udp.v"]
COMMANDS = [
    ["/opt/oss-cad-suite/bin/iverilog", "-g2012", "-DFUNCTIONAL", "-DSIM",
     "-s", "bench", "-o", "/work/simulation.vvp"] + COMPILED,
    ["/opt/oss-cad-suite/bin/vvp", "/work/simulation.vvp"],
]
LIMITS = [
    "Exactly112 frozen external-wire cases and two host-loaded recipes per implementation.",
    "No SDF, extracted delays, analog pads, board, metastability or fabricated-silicon validation.",
    "Not formal RTL/netlist equivalence and not the coupled native84 driver replay.",
    "The ABC delay-target label identifies synthesis input; it is not a verified operating frequency.",
]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + "\n")


def read(path):
    return json.loads(Path(path).read_text())


def local_host(value):
    url = urlsplit(value)
    require(value.startswith("unix:///") and url.scheme == "unix" and not url.netloc
            and url.path.startswith("/") and not url.query and not url.fragment,
            "Only a local Docker Unix socket is permitted")
    return value


def module_guard(path, top):
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", Path(path).read_text(), flags=re.S)
    modules = re.findall(r"\bmodule\s+(\S+)\s*\(", text)
    require(modules == [top], "Expected one flattened mapped top, got " + repr(modules))
    require(not re.search(r"\b(always|initial)\b|`include|\$readmem|\$sdf", text),
            "Mapped input contains procedural RTL, included sources, memory loading or SDF")
    require("sg13cmos5l_" in text, "Mapped input contains no target-library cells")


def execute_inside():
    """Only called in a local offline container, with frozen input mounts."""
    output = Path("/work")
    for command, log_name in zip(COMMANDS, ("compile.log", "simulation.log")):
        with (output / log_name).open("x") as log:
            proc = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                                  timeout=5400, check=False)
        require(proc.returncode == 0, log_name + " failed")
    require("MATRIX_COMPLETE" in (output / "simulation.log").read_text(),
            "Simulation did not complete the full qualification matrix")
    save(output / "execution.json", dict(status="simulation_complete", commands=COMMANDS,
         compiled_verilog_sources=COMPILED, behavioral_asic_compiled=False,
         sdf_annotated=False, cases=112))


def snapshot(source, destination, originals):
    source = Path(source).resolve(strict=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    originals[str(source)] = digest(source)
    require(digest(source) == digest(destination), "Snapshot copy differs")


def run(args):
    from experiments.robust_trigger.audit import audit
    output = args.output.resolve()
    require(ROOT / "build" in output.parents and output.name.startswith("area-replay-"),
            "Use a new build/area-replay-* directory")
    require(not output.exists(), "Output exists; use a fresh attempt directory")
    reference_spec = REFERENCES[args.implementation]
    reference = (args.reference or ROOT / reference_spec["directory"]).resolve(strict=True)
    previous_path = (args.reference_audit or ROOT / reference_spec["audit"]).resolve(strict=True)
    require(digest(ROOT / "experiments/robust_trigger/audit.py") == AUDITOR_SHA,
            "Reference auditor changed")
    require(digest(reference / "bench.v") == reference_spec["bench_sha256"] and
            digest(reference / "observations.json") == reference_spec["observations_sha256"],
            "Wrong frozen qualification reference")
    previous = read(previous_path)
    require(audit(reference) == previous and previous["status"] == "passed" and
            previous["passed_cases"] == 112 and previous["failed_cases"] == 0,
            "Reference independent re-audit failed or changed")
    plan = read(ROOT / "experiments/area_advantage/plan.json")
    require(args.abc_target_ps in plan["mapping"]["abc_delay_target_ps"],
            "Undeclared synthesis mapping target")
    netlist = args.netlist.resolve(strict=True)
    module_guard(netlist, reference_spec["top"])
    pdk = args.pdk_root.resolve(strict=True)
    require(digest(pdk / "LICENSE") == PDK_LICENSE_SHA, "PDK license changed")
    model_directory = pdk / "ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog"
    for name, expected in PDK_FILES.items():
        require(digest(model_directory / name) == expected, "PDK model changed: " + name)
    output.mkdir()
    originals = {}
    (output / "raw").mkdir()
    snapshot(netlist, output / "compiled/netlist.v", originals)
    for name in PDK_FILES:
        snapshot(model_directory / name, output / "compiled" / name, originals)
    snapshot(reference / "bench.v", output / "fixture/bench.v", originals)
    snapshot(Path(__file__), output / "fixture/replay.py", originals)
    snapshot(ROOT / "experiments/robust_trigger/audit.py", output / "fixture/reference_auditor.py", originals)
    snapshot(ROOT / "experiments/area_advantage/plan.json", output / "area-plan.json", originals)
    for name in ("plan.json", "firmware.json", "stimuli.json", "observations.json",
                 "source-manifest.json", "execution.json", "runtime.json"):
        snapshot(reference / name, output / "reference" / name, originals)
    snapshot(previous_path, output / "reference/audit.json", originals)
    for path in sorted((reference / "programs").glob("*.hex")):
        snapshot(path, output / "programs" / path.name, originals)
    for path in sorted((reference / "raw").glob("*.csv")):
        snapshot(path, output / "reference/raw" / path.name, originals)
    for name in read(reference / "source-manifest.json"):
        snapshot(reference / "source" / name, output / "reference/source" / name, originals)
    for name in ("compile.log", "simulation.log", "bench.v"):
        snapshot(reference / name, output / "reference" / name, originals)
    for path in sorted((reference / "programs").glob("*.hex")):
        snapshot(path, output / "reference/programs" / path.name, originals)
    snapshot(pdk / "LICENSE", output / "licenses/LICENSE.IHP-Apache-2.0", originals)
    snapshot(ROOT / "LICENSE", output / "licenses/LICENSE.project", originals)
    if args.implementation == "tempo":
        snapshot(reference / "source/vendor/LICENSE", output / "licenses/LICENSE.Tempo", originals)
    (output / "licenses/NOTICE.txt").write_text(
        "The unchanged IHP standard-cell Verilog and UDP models are Copyright2024 IHP PDK Authors.\n"
        "They are Apache-2.0 licensed; complete terms and original model headers are retained.\n"
        "Source: https://github.com/IHP-GmbH/IHP-Open-PDK/tree/" + PDK_REVISION + "\n"
        "The supplied netlist is a new synthesis product of the implementation named in replay-plan.json.\n"
        "Tempo source attribution is retained in reference/source/vendor and the copied source lock,\n"
        "when Tempo is the implementation. The bench and replay runner are Apache-2.0 licensed.\n")
    snapshot(ROOT / "experiments/robust_trigger/source-lock.json", output / "reference/tempo-source-lock.json", originals)
    input_hashes = {str(p.relative_to(output)): digest(p) for p in sorted(output.rglob("*")) if p.is_file()}
    save(output / "inputs.json", input_hashes)
    save(output / "original-inputs.json", originals)
    save(output / "replay-plan.json", dict(schema="area-mapped-qualification-replay-plan-v1",
         implementation=args.implementation, abc_delay_target_ps=args.abc_target_ps,
         netlist_source=str(netlist), netlist_sha256=digest(netlist), top=reference_spec["top"],
         reference=str(reference), cases=112, original_bench_unchanged=True,
         program_images_unchanged=True, behavioral_asic_compiled=False,
         compiled_verilog_sources=COMPILED, commands=COMMANDS, limits=LIMITS))
    docker = ["docker", "--host", local_host(args.docker_host)]
    inspected = subprocess.run(docker + ["image", "inspect", IMAGE], capture_output=True,
                               text=True, check=True)
    image = json.loads(inspected.stdout)[0]
    require(image["Id"] == IMAGE and image["Os"] == "linux" and image["Architecture"] == "arm64",
            "Unexpected simulation image")
    save(output / "image.json", image)
    container_name = "area-replay-" + hashlib.sha256(str(output).encode()).hexdigest()[:16]
    command = docker + ["create", "--name", container_name, "--network", "none", "--read-only",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "128",
        "--tmpfs", "/tmp:rw,nosuid,nodev,size=256m",
        "--mount", "type=bind,src=" + str(output) + ",dst=/work",
        "--mount", "type=bind,src=" + str(output / "compiled") + ",dst=/compiled,readonly",
        "--mount", "type=bind,src=" + str(output / "fixture") + ",dst=/fixture,readonly",
        "--mount", "type=bind,src=" + str(output / "programs") + ",dst=/work/programs,readonly",
        IMAGE, "python3", "/fixture/replay.py", "--inside"]
    save(output / "command.json", command)
    created = subprocess.run(command, capture_output=True, text=True, check=True)
    container_id = created.stdout.strip()
    save(output / "container.json", json.loads(subprocess.run(docker + ["inspect", container_id],
         capture_output=True, text=True, check=True).stdout))
    with (output / "container.log").open("x") as log:
        try:
            process = subprocess.run(docker + ["start", "--attach", container_id],
                                     stdout=log, stderr=subprocess.STDOUT, timeout=args.timeout)
            returncode = process.returncode
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            subprocess.run(docker + ["stop", "--time", "2", container_id], capture_output=True)
            save(output / "finish.json", dict(status="interrupted_or_timed_out", sources_unchanged=False))
            raise
        finally:
            subprocess.run(docker + ["rm", "--force", container_id], capture_output=True)
    unchanged = all(digest(path) == value for path, value in originals.items())
    copies_unchanged = all(digest(output / path) == value for path, value in input_hashes.items())
    raw = sorted((output / "raw").glob("*.csv"))
    expected_raw = sorted((output / "reference/raw").glob("*.csv"))
    same_names = [p.name for p in raw] == [p.name for p in expected_raw]
    comparisons = [{"id": p.stem, "reference_sha256": digest(p),
                    "mapped_sha256": digest(output / "raw" / p.name) if (output / "raw" / p.name).exists() else None,
                    "byte_identical": (output / "raw" / p.name).exists() and
                    (output / "raw" / p.name).read_bytes() == p.read_bytes()}
                   for p in expected_raw]
    matched = sum(c["byte_identical"] for c in comparisons)
    complete = (output / "execution.json").exists() and read(output / "execution.json")["status"] == "simulation_complete"
    passed = returncode == 0 and complete and unchanged and copies_unchanged and same_names and len(raw) == matched == 112
    report = dict(schema="area-mapped-qualification-replay-v1", status="passed" if passed else "failed",
        implementation=args.implementation, abc_delay_target_ps=args.abc_target_ps,
        netlist_sha256=digest(output / "compiled/netlist.v"), image=IMAGE,
        cases=112, matched_cases=matched, failed_cases=112-matched, raw_file_count=len(raw),
        exact_raw_file_set=same_names, source_inputs_unchanged=unchanged, snapshots_unchanged=copies_unchanged,
        container_returncode=returncode, matrix_complete=complete,
        behavioral_asic_compiled=False, sdf_annotated=False, original_bench_unchanged=True,
        compiled_verilog_sources=COMPILED, reference_audit_sha256=digest(output / "reference/audit.json"),
        replay_plan_sha256=digest(output / "replay-plan.json"), inputs_sha256=digest(output / "inputs.json"),
        comparisons=comparisons, limits=LIMITS)
    save(output / "audit.json", report)
    save(output / "finish.json", dict(status=report["status"], returncode=returncode,
                                     audit_sha256=digest(output / "audit.json")))
    print(json.dumps({key: report[key] for key in ("status", "implementation", "abc_delay_target_ps", "matched_cases", "failed_cases")}))
    require(passed, "Mapped qualification replay failed; all artifacts retained in " + str(output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inside", action="store_true")
    parser.add_argument("--implementation", choices=REFERENCES)
    parser.add_argument("--netlist", type=Path)
    parser.add_argument("--abc-target-ps", type=int, choices=(50000, 20000))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--reference-audit", type=Path)
    parser.add_argument("--pdk-root", type=Path, default=ROOT / "build/physical-closure-tools/pdk")
    parser.add_argument("--docker-host", default="unix://" + str(Path.home() / ".docker/run/docker.sock"))
    parser.add_argument("--timeout", type=int, default=6000)
    args = parser.parse_args()
    if args.inside:
        execute_inside()
    else:
        require(all((args.implementation, args.netlist, args.abc_target_ps, args.output)),
                "--implementation, --netlist, --abc-target-ps and --output are required")
        run(args)


if __name__ == "__main__":
    main()
