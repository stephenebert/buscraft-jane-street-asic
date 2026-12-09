#!/usr/bin/env python3
"""Prepare an isolated fresh ASIC flow from the exact reset candidate."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
EXPECTED = {
    "src/project.v": "0219e0b86b9f9b606421147f8954c1590280523e5dc7bb503e81b0ba85f6d1d8",
    "build/reset-compat-01/candidate-project.v": "d761b29cf37bff2ba279a21dd6c356adc9a19d249278ea2dc0afb794e704904c",
    "src/programmable_output.v": "c8301dd599873c0a52191b9777cffdf721e52d1c5760f30e5cb931a39f891f7a",
    "src/config.json": "e9634783359ff3dd48a2e118a394484157dd53ccaa1551fd1de5db920c2d9bf1",
    "tools/check_physical_reports.py": "567e2b31d7c4af9064cb89e3512d223e6fa0c357fe0f78402d90c9d2bbbfa8f4",
    "build/tt-support-tools/tech/ihp-sg13cmos5l/def/tt_block_6x4_pgvdd.def": "b46d9a0ee8352160e48dbc8312f092f985629061df736c7f46d58686535a76f4",
}
IMAGE = "sha256:d109140b8f17fc54f4fca998beb8124f4949404ec52e339eebd2250854a18b5a"
ARCHIVE = "build/physical-closure-ci/run-35976958169/GDS_logs"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / "build") or not output.name.startswith("reset-physical-"):
        raise ValueError("Output must be a fresh build/reset-physical-* directory")
    output.mkdir(parents=True, exist_ok=False)
    inputs = output / "input"
    inputs.mkdir()
    for name, digest in EXPECTED.items():
        if sha(ROOT / name) != digest:
            raise ValueError("Frozen source mismatch: " + name)
    for folder, commit in (("build/physical-closure-tools/pdk", "2bbec755dc67ca3db0261c3d6163e15735d66710"),
                           ("build/tt-support-tools", "f6bf5c587fba4a4a8abd4c0a03234fccfbf6e61e")):
        actual = subprocess.check_output(["git", "-C", str(ROOT / folder), "rev-parse", "HEAD"], text=True).strip()
        if actual != commit:
            raise ValueError("Dependency commit differs: " + folder)
        subprocess.run(["git", "-C", str(ROOT / folder), "diff", "--quiet", "HEAD", "--"], check=True)
    image = json.loads(subprocess.check_output(["docker", "image", "inspect", IMAGE], text=True))[0]
    if image["Architecture"] != "arm64":
        raise ValueError("Unexpected image architecture")
    save(output / "image-inspect.json", image)
    copies = {
        "project.v": ROOT / "build/reset-compat-01/candidate-project.v",
        "programmable_output.v": ROOT / "src/programmable_output.v",
        "info.yaml": ROOT / "info.yaml",
        "source-config.json": ROOT / "src/config.json",
        "official-merged-config.json": ROOT / ARCHIVE / "src/config_merged.json",
        "official-resolved.json": ROOT / ARCHIVE / "runs/wokwi/resolved.json",
        "check_physical_reports.py": ROOT / "tools/check_physical_reports.py",
        "preflight.py": Path(__file__).resolve().parent / "preflight.py",
    }
    for target, source in copies.items():
        shutil.copy2(source, inputs / target)
    config = json.loads((inputs / "official-merged-config.json").read_text())
    config["VERILOG_FILES"] = ["/input/programmable_output.v", "/input/project.v"]
    config["FP_DEF_TEMPLATE"] = "/work/build/tt-support-tools/tech/ihp-sg13cmos5l/def/tt_block_6x4_pgvdd.def"
    save(inputs / "config.json", config)
    # Repository and tools are read-only. Only this new output directory is writable.
    docker = ["docker", "run", "--network", "none", "--name", output.name,
              "--mount", f"type=bind,source={ROOT},target=/work,readonly",
              "--mount", f"type=bind,source={output},target=/output",
              "--mount", f"type=bind,source={inputs},target=/input,readonly",
              "--workdir", "/output", "--entrypoint", "bash", IMAGE]
    preflight = docker[:]
    preflight[preflight.index("--name") + 1] += "-preflight"
    preflight.insert(2, "--rm")
    preflight += ["-lc", "python3 /input/preflight.py"]
    command = docker + ["-lc", "exec python3 -m librelane --manual-pdk --pdk-root /work/build/physical-closure-tools/pdk --pdk ihp-sg13cmos5l --design-dir /output --run-tag candidate --jobs 4 --condensed /input/config.json"]
    report = dict(schema="reset-physical-preparation-v1", status="prepared", source_commit=subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(), image=IMAGE,
        input_sha256={str(path.relative_to(output)): sha(path) for path in inputs.iterdir()},
        source_sha256={str(source.relative_to(ROOT)): sha(source) for source in copies.values()},
        verified_baseline_inputs=EXPECTED, preflight_command=preflight, flow_command=command,
        fresh_synthesis=True, initial_state_imported=False, old_netlist_or_placement_imported=False,
        source_mount_read_only=True, network="none", output=str(output))
    save(output / "preparation.json", report)
    print(json.dumps({"output": str(output), "preflight_command": preflight, "flow_command": command}, indent=2))


if __name__ == "__main__":
    main()
