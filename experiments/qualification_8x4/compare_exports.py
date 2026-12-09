#!/usr/bin/env python3
"""Compare the eight final views of two build-4 layouts and identify date-only changes."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct

TOP = "tt_um_stephen_ebert_flex"
CORNERS = ("nom_fast_1p32V_m40C", "nom_typ_1p20V_25C", "nom_slow_1p08V_125C")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def gds_without_dates(data):
    # Only BGNLIB and BGNSTR have two six-word timestamps in a GDSII stream.
    result = bytearray(data)
    pos = 0
    counts = {0x01: 0, 0x05: 0}
    while pos < len(data):
        size, kind, dtype = struct.unpack_from(">HBB", data, pos)
        if size < 4 or size % 2 or pos + size > len(data):
            raise ValueError(f"Invalid GDS record at byte {pos}")
        if kind in counts:
            if (size, dtype) != (28, 2):
                raise ValueError(f"Unexpected GDS timestamp record at byte {pos}")
            result[pos + 4:pos + size] = bytes(24)
            counts[kind] += 1
        pos += size
    if counts[0x01] != 1 or counts[0x05] < 1:
        raise ValueError("Missing library or structure timestamps in GDS")
    return result, sum(counts.values())


def without_dates(path, data):
    if path.suffix == ".gds":
        return gds_without_dates(data)
    if path.suffix in (".sdf", ".spef"):
        pattern = rb'^ \(DATE "[^"\r\n]*"\)$' if path.suffix == ".sdf" else rb'^\*DATE "[^"\r\n]*"$'
        cleaned, count = re.subn(pattern, b"<creation date>", data, flags=re.MULTILINE)
        if count != 1:
            raise ValueError(f"Expected one creation date in {path}")
        return cleaned, count
    return data, 0


def views():
    files = [f"gds/{TOP}.gds", f"lef/{TOP}.lef", f"nl/{TOP}.nl.v",
             f"sdc/{TOP}.sdc", f"spef/nom/{TOP}.nom.spef"]
    files.extend(f"sdf/{corner}/{TOP}__{corner}.sdf" for corner in CORNERS)
    return [Path(f) for f in files]


def compare(reference, rebuilt):
    records = []
    for path in views():
        before = (reference / path).read_bytes()
        after = (rebuilt / path).read_bytes()
        left, left_count = without_dates(path, before)
        right, right_count = without_dates(path, after)
        same = left == right and left_count == right_count
        match = "different"
        if before == after:
            match = "identical"
        elif same:
            match = "date_only"
        records.append(dict(path=path.as_posix(), match=match, reference_sha256=sha(before),
                            rebuilt_sha256=sha(after), reference_without_dates_sha256=sha(left),
                            rebuilt_without_dates_sha256=sha(right), date_records=[left_count, right_count]))
    return dict(status="passed" if all(r["match"] != "different" for r in records) else "failed",
                views=records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Reference directory with gds, lef, nl, sdc, sdf and spef")
    parser.add_argument("rebuilt", type=Path, help="Fresh run/final directory")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    record = compare(args.reference, args.rebuilt)
    with args.output.open("x") as stream:
        json.dump(record, stream, indent=2)
        stream.write("\n")
    print(record["status"], "comparing", len(record["views"]), "layout and timing files")
    raise SystemExit(record["status"] != "passed")
