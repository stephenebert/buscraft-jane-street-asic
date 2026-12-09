#!/usr/bin/env python3
"""Independently audit native EEPROM helpers from a completed experiment report.

This reads local artifacts and Git objects only. It neither imports the source
adapter nor compiles/runs the native helpers or the simulation. Function bodies
are located by masking C comments/literals and counting balanced parentheses
and braces, independently of the adapter's complete-function regular expression.
The result covers source/provenance integrity, not the experiment's behavior.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_PATH = "drivers/eeprom/eeprom_at2x.c"
PINS = {
    "old": ("41279af8a416e45b26a08550a3fe882d4aabba5a",
            "c57280992cf90c786409770d64fb432e02a785e0acf6b4b4e709f969fda39197"),
    "fixed": ("62a13fb03b84ab618e6f2a26e36b90d2fcddfb83",
              "b71966010a9aec3865c13943a5b6f31d18fcbf1aaf46b193182cbcd97318da0f"),
}
FUNCTIONS = {"eeprom_at2x_limit_write_count", "eeprom_at24_write", "eeprom_at24_read"}
LICENSE_HASH = "c6596eb7be8581c18be736c846fb9173b69eccf6ef94c5135893ec56bd92ba08"
FLAGS = ["-std=c99", "-O0", "-Wall", "-Wextra", "-Werror", "-Wno-sign-compare"]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def mask_c(source):
    """Preserve indices/newlines while masking comments and quoted literals."""
    result = list(source)
    index = 0
    while index < len(source):
        if source.startswith("//", index):
            end = source.find("\n", index + 2)
            end = len(source) if end < 0 else end
        elif source.startswith("/*", index):
            end = source.find("*/", index + 2)
            if end < 0:
                raise ValueError("Unterminated C block comment")
            end += 2
        elif source[index] in ('"', "'"):
            quote, end = source[index], index + 1
            while end < len(source):
                if source[end] == "\\":
                    end += 2
                elif source[end] == quote:
                    end += 1
                    break
                else:
                    end += 1
            else:
                raise ValueError("Unterminated C literal")
        else:
            index += 1
            continue
        for position in range(index, min(end, len(source))):
            if source[position] != "\n":
                result[position] = " "
        index = end
    return "".join(result)


def balanced_end(masked, start, opening, closing):
    if masked[start] != opening:
        raise ValueError("Expected opening delimiter")
    depth = 1
    position = start + 1
    while position < len(masked) and depth:
        if masked[position] == opening:
            depth += 1
        elif masked[position] == closing:
            depth -= 1
        position += 1
    if depth:
        raise ValueError("Unbalanced C delimiters")
    return position


def function_span(source, name):
    masked = mask_c(source)
    declarations = list(re.finditer(
        r"^static[ \t]+(?:size_t|int)[ \t]+" + re.escape(name) + r"\s*\(",
        masked, re.M))
    if len(declarations) != 1:
        raise ValueError("Expected one declaration of " + name)
    start = declarations[0].start()
    opening = masked.index("(", start)
    cursor = balanced_end(masked, opening, "(", ")")
    while cursor < len(masked) and masked[cursor].isspace():
        cursor += 1
    end = balanced_end(masked, cursor, "{", "}")
    if source[end:end + 1] != "\n":
        raise ValueError("Expected original function's trailing newline")
    end += 1
    exact = source[start:end].encode("utf-8")
    return start, end, exact, {
        "name": name, "start_line": source.count("\n", 0, start) + 1,
        "end_line": source.count("\n", 0, end),
        "sha256": sha(exact), "bytes": len(exact), "body_modified": False,
    }


def audit(report_path, result):
    report_bytes = report_path.read_bytes()
    report = json.loads(report_bytes)
    result.update(report=str(report_path), report_sha256=sha(report_bytes),
                  experiment_status=report.get("status"))
    run_dir = report_path.parent

    def require(name, condition, detail=None):
        item = {"name": name, "passed": bool(condition)}
        if detail is not None:
            item["detail"] = detail
        result["checks"].append(item)
        if not condition:
            raise ValueError("Audit check failed: " + name)

    require("report_schema", report.get("schema") == "protocol-eeprom-breakpoint-v1")
    require("completed_report", report.get("status") in ("passed", "failed"))
    revision = report.get("source_revision", "")
    require("source_revision", re.fullmatch(r"[0-9a-f]{40}", revision) is not None)
    result["experiment_source_revision"] = revision
    artifacts = report["artifacts"]
    before = report["driver_artifacts_before"]

    def artifact(relative, expected=None):
        path = run_dir / relative
        require("artifact_path:" + relative, run_dir in path.resolve().parents)
        data = path.read_bytes()
        digest = sha(data)
        require("artifact_hash:" + relative,
                artifacts.get(relative) == digest and before.get(relative) == digest
                and (expected is None or expected == digest), digest)
        return data

    manifest_bytes = artifact("drivers/manifest.json", report["driver_manifest_sha256"])
    manifest = json.loads(manifest_bytes)
    require("embedded_manifest", manifest == report["drivers"])
    require("protocol", manifest["protocol"] == "at24-stdio-v1")
    require("source_variants", set(manifest["sources"]) == set(PINS)
            and set(manifest["paths"]) == set(PINS))
    require("fix_identity", manifest["fix_commit"] == PINS["fixed"][0]
            and manifest["fix_url"] == "https://github.com/zephyrproject-rtos/zephyr/commit/"
            + PINS["fixed"][0])
    require("workload", manifest["workload"] == {
        "bus_addr": 80, "word_addr": 3, "write_byte": 202, "initial_read_buffer": 53,
        "size": 16, "pagesize": 1, "addr_width": 8, "timeout_ms": 4})

    for name, manifest_key in (("experiments/at24_driver_source.py", "builder_sha256"),
                               ("experiments/at24_driver_shim.c", "shim_sha256")):
        frozen = subprocess.check_output(["git", "show", revision + ":" + name], cwd=ROOT)
        require("frozen_input:" + name,
                sha(frozen) == report["source_sha256"][name] == manifest[manifest_key])
        if manifest_key == "shim_sha256":
            copied = artifact("drivers/at24_driver_shim.c", manifest[manifest_key])
            require("copied_shim_exact", copied == frozen)
    require("license_record", manifest["license"]["sha256"] == LICENSE_HASH
            and manifest["license"]["url"] == "https://raw.githubusercontent.com/"
            "zephyrproject-rtos/zephyr/" + PINS["fixed"][0] + "/LICENSE")
    artifact("drivers/LICENSE.Apache-2.0", LICENSE_HASH)
    attribution = artifact("drivers/ATTRIBUTION.txt").decode("utf-8")
    require("attribution", "Copyright (c) 2019 Vestas Wind Systems A/S." in attribution
            and "Apache-2.0" in attribution)
    compiler = manifest["compiler"]
    require("compiler_flags", compiler["flags"] == FLAGS)
    require("compiler_identity", sha(Path(compiler["path"]).read_bytes()) == compiler["sha256"])
    result["compiler"] = compiler
    result["sources"] = {}
    for variant, (commit, source_hash) in PINS.items():
        prefix = "drivers/" + variant + "/"
        info = manifest["sources"][variant]
        expected_url = ("https://raw.githubusercontent.com/zephyrproject-rtos/zephyr/"
                        + commit + "/" + UPSTREAM_PATH)
        require("source_pin:" + variant, info["commit"] == commit
                and info["url"] == expected_url and info["path"] == UPSTREAM_PATH
                and info["sha256"] == source_hash)
        source_bytes = artifact(prefix + "eeprom_at2x.c", source_hash)
        require("source_bytes:" + variant, len(source_bytes) == info["bytes"])
        source = source_bytes.decode("utf-8")
        generated_bytes = artifact(prefix + "at24_driver_extracted.inc",
                                   info["extracted_source_sha256"])
        generated = generated_bytes.decode("utf-8")
        copyright_end = source.index("*/") + 3
        require("original_copyright:" + variant,
                generated.startswith(source[:copyright_end])
                and "Copyright (c) 2019 Vestas Wind Systems A/S" in source[:copyright_end]
                and "SPDX-License-Identifier: Apache-2.0" in source[:copyright_end])
        records = info["extracted_functions"]
        require("function_set:" + variant, len(records) == 3
                and {item["name"] for item in records} == FUNCTIONS)
        recorded = {item["name"]: item for item in records}
        independent = []
        remaining = list(mask_c(generated))
        for name in sorted(FUNCTIONS):
            unused_start, unused_end, original, record = function_span(source, name)
            start, end, extracted, unused_record = function_span(generated, name)
            require("function_exact:" + variant + ":" + name, extracted == original
                    and generated_bytes.count(original) == 1)
            require("function_metadata:" + variant + ":" + name, record == recorded[name])
            independent.append(record)
            remaining[start:end] = " " * (end - start)
        require("no_extra_executable_source:" + variant, not "".join(remaining).strip())
        binary_path = run_dir / prefix / "at24-driver"
        require("executable_path:" + variant,
                Path(manifest["paths"][variant]).resolve() == binary_path.resolve())
        artifact(prefix + "at24-driver", info["executable_sha256"])
        compiler_log = artifact(prefix + "compiler.log")
        require("compiler_log_empty:" + variant, not compiler_log)
        expected_command = ([compiler["path"]] + FLAGS + ["-I", str(run_dir / prefix),
                            '-DDRIVER_VARIANT="' + variant + '"',
                            str(run_dir / "drivers/at24_driver_shim.c"),
                            "-o", str(binary_path)])
        require("compile_command:" + variant, info["compile_command"] == expected_command)
        result["sources"][variant] = {
            "commit": commit, "url": expected_url, "sha256": source_hash,
            "functions": independent, "generated_sha256": sha(generated_bytes),
            "executable_sha256": info["executable_sha256"],
        }
    require("report_unchanged_during_audit", report_path.read_bytes() == report_bytes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    output = arguments.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    result = {
        "schema": "eeprom-native-source-audit-v1", "status": "incomplete", "checks": [],
        "auditor_sha256": sha(Path(__file__).read_bytes()),
        "scope": "Independent extraction and native artifact provenance only",
        "limits": [
            "Does not execute or establish correctness of either native helper or simulation.",
            "Does not independently reproduce compilation or prove binary/source equivalence.",
            "Compiler identity is checked against the current local compiler file; no remote download occurs.",
            "Experiment status is quoted from its report, not inferred from this source audit.",
        ],
    }
    # Exclusive creation refuses to overwrite any earlier audit or input report.
    with output.open("x", encoding="utf-8") as stream:
        try:
            audit(arguments.report.resolve(), result)
            result["status"] = "passed"
        except Exception as error:
            result["status"] = "failed"
            result["error"] = str(error)
        stream.write(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"native_source_audit": result["status"],
                      "experiment_status": result.get("experiment_status"),
                      "checks": len(result["checks"]), "output": str(output)}))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
