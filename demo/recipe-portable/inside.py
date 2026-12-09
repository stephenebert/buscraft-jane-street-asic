#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the container's tools, then run the recipe qualifier."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def runtime_inventory(expected_architecture):
    """Check the toolchain and record the binaries used by this run."""
    packages = subprocess.check_output(
        ["dpkg-query", "-W", "-f=${Package}\t${Version}\n"], text=True)
    package_architecture = subprocess.check_output(["dpkg", "--print-architecture"], text=True).strip()
    if package_architecture != expected_architecture:
        raise ValueError("Runtime package architecture differs from requested platform")
    versions = dict(line.split("\t", 1) for line in packages.splitlines())
    for package, version in (("python3", "3.11.2-1+b1"), ("iverilog", "11.0-1.1+b1")):
        if versions.get(package) != version:
            raise ValueError("Unexpected runtime package: " + package)
    tools = {}
    for name, command in (("python", [sys.executable, "--version"]),
                          ("iverilog", ["/usr/bin/iverilog", "-V"]),
                          ("vvp", ["/usr/bin/vvp", "-V"])):
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        tools[name] = dict(version_output=result.stdout + result.stderr,
                          executable_sha256=hashlib.sha256(Path(command[0]).read_bytes()).hexdigest())
    return dict(
        schema="recipe-portable-tools-v1", architecture=platform.machine(),
        package_architecture=package_architecture,
        python=platform.python_version(), packages=versions, tools=tools)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--recipe", type=Path, required=True)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--hardware-profile", choices=["flex-v3"], required=True)
    parser.add_argument("--engine", type=int, choices=[0, 1], required=True)
    parser.add_argument("--pin-mapping", required=True)
    parser.add_argument("--writable-mask", required=True)
    parser.add_argument("--expected-architecture", choices=["arm64", "amd64"], required=True)
    args = parser.parse_args()
    try:
        save(args.output / "runtime-tools.json", runtime_inventory(args.expected_architecture))
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from experiments.recipe_preflight.runner import qualify
        report = qualify(json.loads(args.recipe.read_text()), args.output / "qualification",
                         candidate=args.candidate, hardware_profile=args.hardware_profile,
                         engine=args.engine, pin_mapping=tuple(map(int, args.pin_mapping.split(","))),
                         writable_mask=int(args.writable_mask, 0))
        print(json.dumps(dict(status=report["status"], report="qualification/report.json")))
        return 0 if report["status"] == "qualified" else 1
    except Exception as error:
        save(args.output / "runtime-invalid.json", dict(status="invalid", reason=str(error)))
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
