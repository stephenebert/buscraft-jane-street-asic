#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Post-observation diagnostic for upstream IIO scale lookup; no patched helper.

Run inside the recorded local Linux runtime. Synthetic directories contain
the same generic and ambient scale filenames/values as the MAX31855 driver.
Record actual readdir order; do not substitute a fabricated iterator order.
This diagnostic does not change the original Linux experiment predictions.
"""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile


PINNED = {
    "iio_utils.c": "fa47b930d6f38ac51866a1e02b933909bced1c37ae9cd6ea1d3d5b284f729aab",
    "iio_utils.h": "98f0f2739b9c29f0e8b19a629da2904de66666a9ce9594017ed9c890976bb4b1",
}
VALUES = {"in_temp_scale": "250\n", "in_temp_ambient_scale": "62.500000\n"}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source, output = args.source_dir.resolve(), args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    for name, expected in PINNED.items():
        if sha(source / name) != expected:
            raise ValueError("upstream source differs: " + name)
    manifest = {p.name: sha(p) for p in sorted(source.iterdir()) if p.is_file()}
    write(output / "source-manifest.json", manifest)
    report = dict(schema="max31855-scale-lookup-diagnostic-v1", status="running",
                  post_observation=True, upstream_helper_unmodified=True,
                  original_linux_prediction_unchanged=True, cases=[],
                  source_hashes=manifest, platform=platform.platform(),
                  limitations=["Synthetic filesystem lookup; not a second full Linux driver experiment",
                               "Directory order is measured rather than assumed or overridden",
                               "This does not establish novelty, hardware behavior or an upstream fix"])
    binary = output / "scale_lookup_probe"
    compile_command = ["gcc", "-O2", "-Wall", "-Wextra", "-D_GNU_SOURCE",
                       "-I" + str(source), str(source / "scale_lookup_probe.c"),
                       str(source / "iio_utils.c"), "-o", str(binary)]
    report["compile_command"] = compile_command
    compiled = subprocess.run(compile_command, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True)
    (output / "compile.log").write_text(compiled.stdout)
    compiled.check_returncode()
    report["compiler"] = subprocess.check_output(["gcc", "--version"], text=True)
    report["binary_sha256"] = sha(binary)
    orders = [
        ("generic_created_first", ["in_temp_scale", "in_temp_ambient_scale"]),
        ("specific_created_first", ["in_temp_ambient_scale", "in_temp_scale"]),
        ("specific_only", ["in_temp_ambient_scale"]),
        ("generic_only", ["in_temp_scale"]),
        ("neither", []),
    ]
    both_scales = set()
    observed_orders = set()
    for base in (Path("/tmp"), Path("/dev/shm")):
        if not base.is_dir():
            report.setdefault("unavailable_filesystems", []).append(str(base))
            continue
        with tempfile.TemporaryDirectory(prefix="max31855-scale-", dir=base) as temporary:
            root = Path(temporary)
            for label, order in orders:
                folder = root / label
                folder.mkdir()
                for name in order:
                    (folder / name).write_text(VALUES[name])
                command = [str(binary), str(folder)]
                result = subprocess.run(command, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True)
                captured = json.loads(result.stdout) if result.returncode == 0 else None
                record = dict(name=base.name + "_" + label, filesystem_location=str(base),
                              command=command, creation_order=order,
                              file_contents={name: VALUES[name] for name in order},
                              process_returncode=result.returncode, stdout=result.stdout,
                              stderr=result.stderr, observed=captured)
                if captured is not None:
                    matching = [name for name in captured["before"] if name in VALUES]
                    expected = float(VALUES[matching[0]]) if matching else -999.0
                    record["first_matching_filename"] = matching[0] if matching else None
                    record["lookup_matches_observed_order"] = (
                        captured["before"] == captured["after"] and
                        captured["scale"] == expected and
                        (captured["return_code"] >= 0 if matching else captured["return_code"] < 0))
                    if len(order) == 2:
                        both_scales.add(captured["scale"])
                        observed_orders.add(tuple(matching))
                else:
                    record["lookup_matches_observed_order"] = False
                report["cases"].append(record)
                write(output / "result.json", report)
    report["both_present_observed_scales"] = sorted(both_scales)
    report["both_present_actual_orders"] = [list(x) for x in sorted(observed_orders)]
    report["all_lookups_match_first_actual_directory_match"] = all(
        case["lookup_matches_observed_order"] for case in report["cases"])
    report["both_directory_orders_observed"] = len(observed_orders) == 2
    report["order_dependence_demonstrated"] = (
        report["all_lookups_match_first_actual_directory_match"] and
        report["both_directory_orders_observed"] and both_scales == {62.5, 250.0})
    report["source_unchanged"] = all(sha(source / n) == h for n, h in manifest.items())
    report["status"] = "pass" if (report["all_lookups_match_first_actual_directory_match"] and
                                    report["source_unchanged"]) else "fail"
    report["conclusion"] = (
        "The unmodified helper selected 250 or 62.5 according to two actually observed directory orders; "
        "for ambient raw 320 that produces 80000 or 20000 millidegrees."
        if report["order_dependence_demonstrated"] else
        "Lookups recorded, but both actual matching directory orders were not observed; "
        "order-dependence remains a source-grounded inference in this diagnostic.")
    write(output / "result.json", report)
    print(json.dumps({key: report[key] for key in ("status", "order_dependence_demonstrated", "conclusion")}, indent=2))
    return int(report["status"] != "pass")


if __name__ == "__main__":
    raise SystemExit(main())
