# SPDX-License-Identifier: Apache-2.0
"""Rebuild retained integration sources against the existing kernel build.

This post-execution check does not rebuild Linux itself or replace any matrix
input. It compares fresh custom guest/fixture and upstream driver modules with
the exact binaries in the already audited matrix initramfs.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[2]


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("matrix", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--kernel-volume", required=True)
    args = parser.parse_args()
    matrix, output = args.matrix.resolve(), args.output.resolve()
    base = matrix.parent
    require(not output.exists(), "refusing to replace rebuild evidence")
    provenance = read(matrix / "supplemental-provenance-01/report.json")
    require(provenance["status"] == "passed", "first bind upstream and matrix binaries")
    manifest = read(matrix / "source-manifest.json")
    image = (base / "runtime-image.txt").read_text().strip()
    require(re.fullmatch(r"sha256:[0-9a-f]{64}", image), "immutable runtime required")
    endpoint = Path.home() / ".docker/run/docker.sock"
    if not endpoint.exists():
        endpoint = Path("/var/run/docker.sock")
    require(endpoint.exists(), "local Docker socket required")
    output.mkdir(parents=True)
    (output / "checker.py").write_bytes(Path(__file__).read_bytes())
    work = output / "work"
    fixture = work / "experiments/linux_integration"
    fixture.mkdir(parents=True)
    sources = {}
    for name in ("Kbuild", "kernel_fixture.c", "guest.c", "guest_protocol.h"):
        relative = "experiments/linux_integration/" + name
        source = matrix / "sources" / relative
        require(sha(source) == manifest[relative], "matrix snapshot mismatch: " + name)
        shutil.copyfile(source, fixture / name)
        sources[relative] = sha(source)

    prefix = ["docker", "--host", "unix://" + str(endpoint), "run", "--rm",
              "--pull", "never", "--network", "none", "--read-only",
              "--cap-drop", "ALL", "--tmpfs", "/tmp:rw,nosuid",
              "--mount", "type=volume,src=" + args.kernel_volume + ",dst=/kernel-work,readonly",
              "--mount", "type=bind,src=" + str(work) + ",dst=/work"]
    commands = []

    def execute(label, command, extra_mount=None):
        docker = prefix + ([] if extra_mount is None else ["--mount", extra_mount]) + [image] + command
        result = subprocess.run(docker, text=True, capture_output=True, timeout=180)
        (output / (label + ".stdout.log")).write_text(result.stdout)
        (output / (label + ".stderr.log")).write_text(result.stderr)
        commands.append(dict(label=label, command=docker, returncode=result.returncode))
        (output / "commands.json").write_text(json.dumps(commands, indent=2) + "\n")
        require(result.returncode == 0, "build failed: " + label)

    try:
        execute("fixture", ["make", "-C", "/kernel-work/build", "ARCH=arm64",
                            "M=/work/experiments/linux_integration", "modules"])
        execute("guest", ["gcc", "-static", "-O2", "-Wall", "-Wextra", "-Werror",
                          "experiments/linux_integration/guest.c", "-o", "experiments/linux_integration/guest"])
        matches = []
        for name in ("kernel_fixture.ko", "guest"):
            original = matrix / "old-none/rootfs" / name
            rebuilt = fixture / name
            require(sha(original) == sha(rebuilt), "rebuilt binary differs: " + name)
            matches.append(dict(binary=name, original_sha256=sha(original), rebuilt_sha256=sha(rebuilt)))
        for variant in ("old", "race_fix", "complete_fix"):
            module = output / ("module-" + variant)
            module.mkdir()
            for source in provenance["upstream"]:
                if source["variant"] != variant:
                    continue
                pinned = matrix / "supplemental-provenance-01/upstream" / variant / source["file"]
                require(sha(pinned) == source["sha256"], "upstream source changed")
                shutil.copyfile(pinned, module / pinned.name)
                sources[variant + "/" + pinned.name] = sha(pinned)
            (module / "Kbuild").write_text("obj-m += pinctrl-mcp23s08.o\nobj-m += pinctrl-mcp23s08_i2c.o\n")
            mount = "type=bind,src=" + str(module) + ",dst=/kernel-work/module-" + variant
            execute(variant, ["make", "-C", "/kernel-work/build", "ARCH=arm64",
                              "M=/kernel-work/module-" + variant, "-j4", "modules"], mount)
            for name in ("pinctrl-mcp23s08.ko", "pinctrl-mcp23s08_i2c.ko"):
                original = matrix / (variant + "-none/rootfs") / name
                rebuilt = module / name
                require(sha(original) == sha(rebuilt), "rebuilt upstream module differs: " + variant + "/" + name)
                matches.append(dict(binary=variant + "/" + name,
                                    original_sha256=sha(original), rebuilt_sha256=sha(rebuilt)))
        record = dict(schema="full-linux-rtl-postrun-source-rebuild-v1", status="passed",
                      verified_at_utc=datetime.now(timezone.utc).isoformat(),
                      runtime_image=image, kernel_volume=args.kernel_volume,
                      input_sources=sources, matches=matches,
                      prior_provenance_report_sha256=sha(matrix / "supplemental-provenance-01/report.json"),
                      source_manifest_sha256=sha(matrix / "source-manifest.json"),
                      limits=["Reuses the preserved configured Linux build, mounted read-only; Linux itself was not rebuilt.",
                              "Fresh external-module and guest builds match the actual tested initramfs binaries byte-for-byte.",
                              "Post-execution provenance, not retroactive pre-execution freezing or independent host attestation."])
        (output / "report.json").write_text(json.dumps(record, indent=2) + "\n")
        print(json.dumps(dict(status=record["status"], matching_binaries=len(matches))))
    except Exception as error:
        (output / "failure.json").write_text(json.dumps(dict(status="failed", error=repr(error)), indent=2) + "\n")
        raise


if __name__ == "__main__":
    main()
