#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Offline fresh baseline/candidate synthesis and unplaced STA; never full flow."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
import glob
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path("/output") if sys.argv[1:] == ["--container-preflight"] else Path(__file__).resolve().parents[2]
BASELINE = "9c9ca33e41893ab51810c647d0118c54be37b3cf"
IMAGE = "sha256:d109140b8f17fc54f4fca998beb8124f4949404ec52e339eebd2250854a18b5a"
TT = "f6bf5c587fba4a4a8abd4c0a03234fccfbf6e61e"
PDK = "2bbec755dc67ca3db0261c3d6163e15735d66710"
OPENROAD = "dcf36133a369abc8f3c5e5738cd4d82e4903c0e0"
CONFIG_HASH = "549bff418ea80b4f3c69bb010668703fb5cdfb2fba4211a6ed07f600b56d856f"
RESOLVED_HASH = "48ef576ce36314cbe246f558ac18f03d74015a30a4f1c60f7a8626ba53139d7a"
RTL = ("src/flex_core.v", "src/flex_loader.v", "src/flex_top.v")
TOP = "tt_um_stephen_ebert_flex"
STOP = "OpenROAD.STAPrePNR"


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    with Path(path).open("x") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")


def capture(argv, cwd=None):
    return subprocess.check_output(list(map(str, argv)), cwd=cwd, text=True).strip()


def main_identity(main):
    return {"path": str(main), "head": capture(["git", "rev-parse", "HEAD"], main),
            "status": capture(["git", "status", "--porcelain=v1", "--untracked-files=all"], main),
            "tracked_diff_sha256": hashlib.sha256(subprocess.check_output(
                ["git", "diff", "--binary", "HEAD", "--"], cwd=main)).hexdigest(),
            "rtl_sha256": {name: sha(main / name) for name in RTL}}


def normalize(value):
    if isinstance(value, dict):
        return {key: normalize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [normalize(item) for item in value]
    if isinstance(value, str):
        return re.sub(r"/nix/store/[^/]+/lib/python[^/]+/site-packages/librelane/scripts",
                      "/PINNED_LIBRELANE/scripts", value)
    return value


def preflight():
    from librelane.config import Config
    from librelane.flows import Flow
    config = "/input/config.json"
    meta = Config.get_meta(config)
    flow = Flow.factory.get(meta.flow).Substitute(meta.substituting_steps)
    resolved, _ = Config.load(config, flow.get_all_config_variables(flow),
        pdk_root="/assets/pdk", pdk="ihp-sg13cmos5l", design_dir="/output")
    new = json.loads(resolved.dumps())
    old = read("/input/reference-resolved.json")
    require(normalize(new) == normalize(old), "resolved settings differ from accepted 2 ns reference")
    require(new["CLOCK_PERIOD"] == 25 and new["IO_DELAY_CONSTRAINT"] == 40
        and new["DIE_AREA"] == [0, 0, 1289.28, 710.64]
        and new["PL_RESIZER_SETUP_SLACK_MARGIN"] == new["GRT_RESIZER_SETUP_SLACK_MARGIN"] == 2,
        "clock, I/O, geometry or optimizer settings differ")
    steps = [step.id for step in flow.Steps]
    require(len(steps) == 80 and steps.index(STOP) == 11, "flow definition changed")
    files = {}
    def collect(value):
        if isinstance(value, dict):
            for item in value.values(): collect(item)
        elif isinstance(value, list):
            for item in value: collect(item)
        elif isinstance(value, str) and value.startswith("/"):
            for path in glob.glob(value):
                if Path(path).is_file(): files[path] = sha(path)
    collect(new)
    version = capture(["python3", "-m", "librelane", "--version"])
    openroad = capture(["openroad", "-version"])
    require(version.startswith("LibreLane v3.1.0.dev3") and openroad == OPENROAD,
            "pinned runtime changed")
    save("/output/preflight-resolved.json", new)
    save("/output/preflight.json", {"status": "passed", "steps": steps,
        "executed_through": STOP, "resolved_file_sha256": files,
        "librelane": version, "openroad": openroad, "physical_steps_executed": False})


def run(args):
    output = args.output.resolve()
    require(ROOT / "build" in output.parents and not output.exists(), "choose a fresh directory under build/")
    require(capture(["git", "rev-parse", "HEAD"], ROOT) == BASELINE, "candidate checkout base changed")
    main = args.main.resolve()
    initial_main = main_identity(main)
    require(initial_main["head"] == BASELINE, "production main HEAD changed before screen")
    assets, reference = args.assets.resolve(), args.reference.resolve()
    pdk, tt = assets / "build/physical-closure-tools/pdk", assets / "build/tt-support-tools"
    require(capture(["git", "rev-parse", "HEAD"], tt) == TT and
        not capture(["git", "status", "--porcelain"], tt), "cached TT checkout differs")
    require((pdk / "ihp-sg13cmos5l/SOURCES").read_text().strip() == "IHP-Open-PDK " + PDK,
            "cached PDK revision differs")
    require(sha(reference / "input/config.json") == CONFIG_HASH and
            sha(reference / "preflight-resolved.json") == RESOLVED_HASH, "accepted reference differs")
    manifest = read(ROOT / "results/hardware_margin_20261029_manifest.json")["files"]
    for suffix, digest in (("input/config.json", CONFIG_HASH), ("preflight-resolved.json", RESOLVED_HASH)):
        require(manifest["project/build/hardware-margin-40mhz-02/" + suffix]["sha256"] == digest,
                "accepted reference manifest differs")
    config = read(reference / "input/config.json")
    for key, value in read(ROOT / "src/config.json").items():
        require(key == "//" or config.get(key) == value, "source configuration differs: " + key)
    docker = [str(args.docker.resolve()), "--host", "unix://" + str(args.socket.resolve())]
    image = json.loads(capture(docker + ["image", "inspect", IMAGE]))[0]
    require(image["Id"] == IMAGE and image["Architecture"] == "arm64", "cached image differs")
    output.mkdir(parents=True)
    inputs = output / "input"
    inputs.mkdir()
    records = {}
    def snapshot(source, name):
        target = inputs / name
        digest = sha(source)
        shutil.copyfile(source, target)
        require(sha(source) == sha(target) == digest, "source changed while snapshotting")
        target.chmod(0o444)
        records[name] = {"original": str(source), "sha256": digest}
    snapshot(Path(__file__), "run.py")
    snapshot(ROOT / "experiments/identity_physical/PLAN.md", "PLAN.md")
    snapshot(ROOT / "experiments/flexibility/map.py", "map_helpers.py")
    snapshot(reference / "input/config.json", "config.json")
    snapshot(reference / "preflight-resolved.json", "reference-resolved.json")
    snapshot(ROOT / "src/config.json", "source-config.json")
    snapshot(pdk / "ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib", "library.lib")
    source_hashes = {}
    for name in RTL:
        target = inputs / Path(name).name
        if args.variant == "baseline":
            target.write_bytes(subprocess.check_output(["git", "show", BASELINE + ":" + name], cwd=ROOT))
            target.chmod(0o444)
            records[target.name] = {"original": "git:" + BASELINE + ":" + name, "sha256": sha(target)}
        else:
            snapshot(ROOT / name, target.name)
        source_hashes[name] = sha(target)
    save(output / "image-inspect.json", image)
    save(output / "inputs.json", records)
    save(output / "main-before.json", initial_main)
    common = docker + ["run", "--rm", "--pull", "never", "--network", "none", "--cpus", "4",
        "--mount", f"type=bind,source={pdk},target=/assets/pdk,readonly",
        "--mount", f"type=bind,source={tt},target=/assets/tt,readonly",
        "--mount", f"type=bind,source={output},target=/output",
        "--mount", f"type=bind,source={inputs},target=/input,readonly",
        "--mount", f"type=bind,source={inputs},target=/output/input,readonly",
        "--workdir", "/output", "--entrypoint", "python3", IMAGE]
    commands = [common + ["/input/run.py", "--container-preflight"],
        common + ["-m", "librelane", "--manual-pdk", "--pdk-root", "/assets/pdk",
                  "--pdk", "ihp-sg13cmos5l", "--design-dir", "/output", "--run-tag", "screen",
                  "--jobs", "4", "--condensed", "--to", STOP, "/input/config.json"]]
    save(output / "preparation.json", {"variant": args.variant, "baseline_commit": BASELINE,
        "source_sha256": source_hashes, "commands": commands, "image": IMAGE,
        "fresh_synthesis": True, "initial_state_imported": False, "stop_after": STOP,
        "network": "none", "config_sha256": CONFIG_HASH})
    try:
        for label, command in zip(("preflight", "flow"), commands):
            start = time.monotonic()
            with (output / (label + ".log")).open("x") as log:
                process = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
            save(output / (label + "-execution.json"), {"argv": command, "returncode": process.returncode,
                "elapsed_seconds": time.monotonic() - start})
            require(process.returncode == 0, label + " failed; see retained log")
        flow = output / "runs/screen"
        phases = sorted(path.name for path in flow.iterdir() if re.match(r"\d\d-", path.name))
        require(phases[-1] == "12-openroad-staprepnr", "screen ran beyond its intended stop")
        metrics = read(flow / "12-openroad-staprepnr/state_out.json")["metrics"]
        netlist = read(flow / "06-yosys-synthesis" / (TOP + ".nl.v.json"))["modules"][TOP]
        counts = Counter(cell["type"] for cell in netlist["cells"].values())
        # Run the exact retained parser, rather than an evolving checkout copy.
        import importlib.util
        spec = importlib.util.spec_from_file_location("identity_area_helpers", inputs / "map_helpers.py")
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        areas = helper.liberty_areas((inputs / "library.lib").read_text())
        require(not set(counts) - set(areas), "generic or unknown mapped cells remain")
        area = sum((areas[cell] * count for cell, count in counts.items()), Decimal(0))
        require(abs(area - Decimal(str(metrics["design__instance__area"]))) < Decimal("0.00001"),
                "independent Liberty area differs from synthesis")
        require(metrics["synthesis__check_error__count"] == metrics["design__instance_unmapped__count"] == 0,
                "synthesis checks failed")
        for name, record in records.items():
            require(sha(inputs / name) == record["sha256"], "retained input changed: " + name)
        if args.variant == "candidate":
            require(all(sha(ROOT / name) == digest for name, digest in source_hashes.items()),
                    "candidate RTL changed during screen")
        final_main = main_identity(main)
        save(output / "main-after.json", final_main)
        require(final_main == initial_main, "production main changed during screen")
        result = {"schema": "buscraft-identity-prepnr-screen-v1", "status": "observed",
            "variant": args.variant, "source_sha256": source_hashes, "baseline_commit": BASELINE,
            "completed_utc": datetime.now(timezone.utc).isoformat(), "main_unchanged": True,
            "cell_count": sum(counts.values()), "cell_counts": dict(counts), "liberty_area": str(area),
            "metrics": metrics, "phases": phases, "timing_closure_verified": False,
            "routed_fit_verified": False, "sdf_simulation_performed": False,
            "scope": "Unplaced synthesis and prePNR STA only; not final timing qualification",
            "artifacts": {str(path.relative_to(output)): sha(path)
                for path in sorted(output.rglob("*")) if path.is_file()}}
        save(output / "result.json", result)
        print(json.dumps({key: result[key] for key in ("status", "variant", "cell_count", "liberty_area")}))
    except BaseException as error:
        save(output / "failure.json", {"error": repr(error), "source_sha256": source_hashes,
            "main_after": main_identity(main)})
        raise


def compare(args):
    output = args.output.resolve()
    require(ROOT / "build" in output.parents and not output.exists(), "choose a new report under build/")
    variants = {}
    for label, folder in (("baseline", args.baseline.resolve()), ("candidate", args.candidate.resolve())):
        result = read(folder / "result.json")
        require(result["variant"] == label and result["status"] == "observed", "wrong variant/outcome")
        for name, digest in result["artifacts"].items():
            require(sha(folder / name) == digest, "retained evidence changed: " + name)
        variants[label] = result
    baseline, candidate = variants["baseline"], variants["candidate"]
    require(read(args.baseline / "preparation.json")["config_sha256"] ==
            read(args.candidate / "preparation.json")["config_sha256"] == CONFIG_HASH, "configurations differ")
    before, after = (read(folder / "preflight.json")["resolved_file_sha256"]
                     for folder in (args.baseline, args.candidate))
    changed = {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)}
    require(changed <= {"/input/" + Path(name).name for name in RTL}, "resolved support inputs differ")
    ratio = Decimal(candidate["liberty_area"]) / Decimal(baseline["liberty_area"])
    deltas = {key: candidate["metrics"][key] - value for key, value in baseline["metrics"].items()
              if (key.startswith("timing__") or "violation__count" in key)
              and key in candidate["metrics"]}
    result = {"schema": "buscraft-identity-prepnr-comparison-v1", "status": "observed",
        "baseline": str(args.baseline.resolve()), "candidate": str(args.candidate.resolve()),
        "result_sha256": {label: sha(folder / "result.json") for label, folder in
            (("baseline", args.baseline), ("candidate", args.candidate))},
        "candidate_source_sha256": candidate["source_sha256"],
        "candidate_matches_checkout": all(sha(ROOT / name) == digest for name, digest in candidate["source_sha256"].items()),
        "area_ratio": str(ratio), "area_increase_percent": str((ratio - 1) * 100),
        "cell_count_delta": candidate["cell_count"] - baseline["cell_count"],
        "timing_and_electrical_metric_deltas": deltas,
        "timing_closure_verified": False, "routed_fit_verified": False,
        "scope": "Both designs are unplaced; existing routed baseline itself fails this preliminary STA. Deltas only."}
    save(output, result)
    print(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    run_parser = sub.add_parser("run")
    run_parser.add_argument("--variant", choices=("baseline", "candidate"), required=True)
    run_parser.add_argument("--output", type=Path, required=True)
    run_parser.add_argument("--assets", type=Path, default=ROOT.parent / "protocol-emulator-asic")
    run_parser.add_argument("--reference", type=Path, default=ROOT.parent / "buscraft-hardware-exploration/build/hardware-margin-40mhz-02")
    run_parser.add_argument("--main", type=Path, default=ROOT.parent / "protocol-emulator-submission")
    run_parser.add_argument("--docker", type=Path, default=Path("/Applications/Docker.app/Contents/Resources/bin/docker"))
    run_parser.add_argument("--socket", type=Path, default=Path.home() / ".docker/run/docker.sock")
    comparison = sub.add_parser("compare")
    comparison.add_argument("--baseline", type=Path, required=True)
    comparison.add_argument("--candidate", type=Path, required=True)
    comparison.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    (run if args.action == "run" else compare)(args)


if __name__ == "__main__":
    if sys.argv[1:] == ["--container-preflight"]:
        preflight()
    else:
        main()
