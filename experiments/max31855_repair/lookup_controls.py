#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the compiled repaired helper on actual filesystem directory orders."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

# Target ABI: these are Linux errno values, even when the offline auditor
# executes on macOS. Never derive expected target errors from the host OS.
LINUX_ERRNO = dict(ENOENT=2, ENODATA=61, EINVAL=22, ERANGE=34,
                   EOVERFLOW=75, EISDIR=21, EACCES=13)
G = "in_temp_scale"
S = "in_temp_ambient_scale"
CASES = [
    ("generic_created_first", [(G, "250\n"), (S, "62.5\n")], 0, 62.5),
    ("specific_created_first", [(S, "62.5\n"), (G, "250\n")], 0, 62.5),
    ("specific_only", [(S, "62.5\n")], 0, 62.5),
    ("generic_only", [(G, "250\n")], 0, 250),
    ("absent", [], -LINUX_ERRNO["ENOENT"], -999),
    ("unrelated_only", [("in_voltage_scale", "999\n"), ("in_temp_other_scale", "888\n")], -LINUX_ERRNO["ENOENT"], -999),
    ("unrelated_with_specific", [("in_voltage_scale", "999\n"), (S, "62.5\n")], 0, 62.5),
    ("specific_malformed", [(G, "250\n"), (S, "invalid\n")], -LINUX_ERRNO["ENODATA"], -999),
    ("generic_malformed", [(G, "invalid\n")], -LINUX_ERRNO["ENODATA"], -999),
    ("specific_empty", [(G, "250\n"), (S, "")], -LINUX_ERRNO["ENODATA"], -999),
    ("specific_trailing_junk", [(G, "250\n"), (S, "62.5x\n")], -LINUX_ERRNO["EINVAL"], -999),
    ("specific_second_value", [(G, "250\n"), (S, "62.5\n250\n")], -LINUX_ERRNO["EINVAL"], -999),
    ("specific_embedded_nul", [(G, "250\n"), (S, "62.5\x00garbage\n")], -LINUX_ERRNO["EINVAL"], -999),
    ("specific_oversized", [(G, "250\n"), (S, "62.5" + " " * 124)], -LINUX_ERRNO["EOVERFLOW"], -999),
    ("specific_127_bytes", [(S, "62.5" + " " * 123)], 0, 62.5),
    ("specific_nan", [(G, "250\n"), (S, "nan\n")], -LINUX_ERRNO["ERANGE"], -999),
    ("specific_infinite", [(G, "250\n"), (S, "inf\n")], -LINUX_ERRNO["ERANGE"], -999),
    ("specific_overflow", [(G, "250\n"), (S, "1e999\n")], -LINUX_ERRNO["ERANGE"], -999),
    ("specific_underflow", [(G, "250\n"), (S, "1e-999\n")], -LINUX_ERRNO["ERANGE"], -999),
    ("specific_directory", [(G, "250\n"), (S, None)], -LINUX_ERRNO["EISDIR"], -999),
    ("specific_unreadable", [(G, "250\n"), (S, "62.5\n")], -LINUX_ERRNO["EACCES"], -999),
    ("malformed_generic_ignored", [(G, "invalid\n"), (S, "62.5\n")], 0, 62.5),
    ("negative_specific", [(S, " -1.25 \n\t\n")], 0, -1.25),
    ("zero_specific", [(G, "250\n"), (S, "0\n")], 0, 0),
]


def controls(binary, bases=("/tmp", "/dev/shm")):
    cases, orders = [], set()
    for base in bases:
        with tempfile.TemporaryDirectory(prefix="max31855-repair-", dir=base) as temporary:
            Path(temporary).chmod(0o755)
            for name, files, expected_code, expected_scale in CASES:
                folder = Path(temporary) / name
                folder.mkdir()
                for filename, value in files:
                    if value is None:
                        (folder / filename).mkdir()
                    else:
                        (folder / filename).write_text(value)
                run_as = None
                if name == "specific_unreadable":
                    (folder / S).chmod(0)
                    if os.geteuid() == 0:
                        run_as = lambda: os.setuid(65534)
                result = subprocess.run([str(binary), str(folder)], capture_output=True, text=True,
                                        preexec_fn=run_as)
                observed = json.loads(result.stdout) if result.returncode == 0 else {}
                passed = (result.returncode == 0 and observed.get("return_code") == expected_code
                          and observed.get("scale") == expected_scale
                          and observed.get("before") == observed.get("after"))
                if name in ("generic_created_first", "specific_created_first"):
                    orders.add(tuple(x for x in observed.get("before", []) if x in (G, S)))
                cases.append(dict(name=name, filesystem=base, files=files,
                                  expected_return_code=expected_code, expected_scale=expected_scale,
                                  observed=observed, returncode=result.returncode,
                                  stdout=result.stdout, stderr=result.stderr, passed=passed))
    return dict(schema="max31855-repair-lookup-controls-v1", error_abi="linux", cases=cases,
                binary_sha256=hashlib.sha256(Path(binary).read_bytes()).hexdigest(),
                runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                actual_matching_orders=[list(x) for x in sorted(orders)],
                both_actual_directory_orders_observed=orders == {(G, S), (S, G)},
                passed=all(c["passed"] for c in cases) and orders == {(G, S), (S, G)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = controls(args.binary.resolve())
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(json.dumps(dict(passed=report["passed"], cases=len(report["cases"]))))
    raise SystemExit(not report["passed"])
