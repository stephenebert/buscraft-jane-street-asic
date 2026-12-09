#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a separately labelled local repair of the pinned IIO userspace helper."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
ORIGINAL = "fa47b930d6f38ac51866a1e02b933909bced1c37ae9cd6ea1d3d5b284f729aab"
PATCHED = "71645bb8412372c535b2556109c3788d073345cb39e309f5eb6c5246d8a0dd7d"
UPSTREAM = {
    "iio_utils.c": ORIGINAL,
    "iio_utils.h": "98f0f2739b9c29f0e8b19a629da2904de66666a9ce9594017ed9c890976bb4b1",
    "iio_generic_buffer.c": "a9e4ea2cd4c6f89d367fe390c291481d7cd36cd873ccd0e68b6a378fdc45c5fc",
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def apply_exact(source, patch):
    """Apply this unified diff without fuzz, offsets or an external dependency."""
    lines, result, cursor = source.splitlines(True), [], 0
    changes = patch.splitlines(True)
    if changes[:2] != ["--- a/iio_utils.c\n", "+++ b/iio_utils.c\n"]:
        raise ValueError("unexpected patch target")
    for line in changes[2:]:
        if line.startswith("@@ "):
            match = re.fullmatch(r"@@ -(\d+)(?:,\d+)? \+\d+(?:,\d+)? @@\n", line)
            if not match or int(match[1]) - 1 < cursor:
                raise ValueError("invalid patch hunk")
            start = int(match[1]) - 1
            result.extend(lines[cursor:start])
            cursor = start
        elif line.startswith((" ", "-")):
            if cursor >= len(lines) or lines[cursor] != line[1:]:
                raise ValueError("patch context mismatch")
            cursor += 1
            if line.startswith(" "):
                result.append(line[1:])
        elif line.startswith("+"):
            result.append(line[1:])
        else:
            raise ValueError("unsupported patch line")
    result.extend(lines[cursor:])
    return "".join(result)


def build(kernel, output):
    kernel, output = Path(kernel).resolve(), Path(output).resolve()
    upstream = kernel / "upstream/tools/iio"
    for name, digest in UPSTREAM.items():
        if sha(upstream / name) != digest:
            raise ValueError("pinned upstream source differs: " + name)
    output.mkdir(parents=True, exist_ok=False)
    source = output / "patched"
    source.mkdir()
    for name in UPSTREAM:
        shutil.copy2(upstream / name, source / name)
    patch = ROOT / "experiments/max31855_repair/iio-utils-specific-first.patch"
    (source / "iio_utils.c").write_text(apply_exact((source / "iio_utils.c").read_text(), patch.read_text()))
    (output / "patch.log").write_text("Applied exact unified diff; no offsets or fuzz; no external patch dependency.\n")
    if sha(source / "iio_utils.c") != PATCHED:
        raise ValueError("patched helper differs")
    shutil.copytree(kernel / "include", output / "include")
    commands = []
    for name, main in (("iio_generic_buffer", source / "iio_generic_buffer.c"),
                       ("scale_lookup_probe", ROOT / "experiments/max31855_linux/scale_lookup_probe.c")):
        cmd = ["gcc", "-static", "-O2", "-Wall", "-Wextra", "-D_GNU_SOURCE",
               "-I" + str(source), "-I" + str(output / "include"),
               str(main), str(source / "iio_utils.c"), "-o", str(output / name)]
        result = subprocess.run(cmd, capture_output=True, text=True)
        (output / (name + "-build.log")).write_text(result.stdout + result.stderr)
        result.check_returncode()
        commands.append(cmd)
    receipt = dict(schema="max31855-userspace-repair-build-v1",
                   linux_revision="50bdc4d44110acb5f45670227b16b9fbbaf08527",
                   original_sources=UPSTREAM, patched_helper_sha256=PATCHED,
                   patch_sha256=sha(patch), commands=commands,
                   compiler=subprocess.check_output(["gcc", "--version"], text=True),
                   source_hashes={str(p.relative_to(output)): sha(p) for p in sorted(output.rglob("*"))
                                  if p.is_file() and p.suffix in (".c", ".h")},
                   binaries={name: sha(output / name) for name in ("iio_generic_buffer", "scale_lookup_probe")})
    save(output / "build.json", receipt)
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.kernel, args.output), indent=2))
