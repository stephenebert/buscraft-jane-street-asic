# SPDX-License-Identifier: Apache-2.0
"""Reconstruct the six changes in memory from a clean Linux source tree."""
import argparse
import difflib
from hashlib import sha256
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
CHANGES = ("ds1621", "lm77", "lm63", "ad7414", "adm1025", "lm95241")
EIGHT = {f"drivers/hwmon/{name}.c" for name in (*CHANGES, "adm1029", "emc2103")}
# Digests of the complete "sha256sum drivers/hwmon/*.c" lists from the build.
LISTS = {
    "stock": "39c0195d081d35107b4c1d035a98a99cc8f7e95bfc47ffd346dfb8b300954714",
    "control": "3a1dfd50367114d91eaed1b8929a1cc48c83eee59435e213056ca3d9fe8131f5",
}


def check_files(files, label):
    entries = {k: f"{sha256(files[k]).hexdigest()}  {k}\n" for k in sorted(files)}
    subset = "".join(line for k, line in entries.items() if k in EIGHT)
    if subset.encode() != (HERE / f"{label}-source.sha256").read_bytes():
        raise SystemExit(f"Unexpected {label} source for one of the eight drivers")
    manifest = "".join(entries.values()).encode()
    if sha256(manifest).hexdigest() != LISTS[label]:
        raise SystemExit(f"Check the full {label} drivers/hwmon/*.c list against c912c0c963de")


def reconstruct(old, hunks):
    """Handle just the explicit line counts used by this unified diff."""
    lines = old.copy()
    parts = re.split(rb"(?m)^@@ -(\d+),(\d+) \+(\d+),(\d+) @@\n", hunks)
    for i in range(1, len(parts), 5):
        start, count, new_start, new_count = map(int, parts[i:i + 4])
        edits = parts[i + 4].splitlines(keepends=True)
        before = [s[1:] for s in edits if s[:1] in (b" ", b"-")]
        after = [s[1:] for s in edits if s[:1] in (b" ", b"+")]
        if old[start - 1:start - 1 + count] != before or len(after) != new_count:
            raise SystemExit(f"Patch disagrees with source at line {start}")
        lines[new_start - 1:new_start - 1 + count] = after
    return lines


def main(tree):
    files = {p.relative_to(tree).as_posix(): p.read_bytes()
             for p in (tree / "drivers/hwmon").glob("*.c")}
    check_files(files, "stock")
    patch = (HERE / "controls.patch").read_bytes()
    sections = re.split(rb"(?m)^--- a/[^\n]+\n\+\+\+ b/[^\n]+\n", patch)[1:]
    if len(sections) != len(CHANGES):
        raise SystemExit("Expected six driver changes")
    rebuilt = []
    for driver, section in zip(CHANGES, sections):
        path = f"drivers/hwmon/{driver}.c"
        old = files[path].splitlines(keepends=True)
        new = reconstruct(old, section)
        files[path] = b"".join(new)
        rebuilt.extend(difflib.diff_bytes(difflib.unified_diff, old, new,
                                         b"a/" + path.encode(), b"b/" + path.encode()))
    check_files(files, "control")
    if b"".join(rebuilt) != patch:
        raise SystemExit("Regenerated diff disagrees with controls.patch")
    print(f"PASS  Both lists of {len(files)} source hashes match. Six changes reproduce controls.patch.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path, help="Linux source root at c912c0c963de")
    main(parser.parse_args().tree)
