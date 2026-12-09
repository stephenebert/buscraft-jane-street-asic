# SPDX-License-Identifier: GPL-2.0-only
"""Exact Linux debugfs/read/IRQ excerpts in a bounded native shim, not Linux.

Only offline hash-pinned inputs are accepted. Output includes complete upstream
source, the license, exact excerpts, transparent shim and a predeclared workload.
No production RTL or existing experiment outputs are modified.
"""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import re
import shutil
import subprocess

if __package__:
    from .mcp23x17_source import SOURCES
else:
    from mcp23x17_source import SOURCES

ROOT = Path(__file__).resolve().parents[1]
SHIM = Path(__file__).with_name("mcp23017_debugfs_shim.c")
LICENSE_SHA256 = "f6b78c087c3ebdf0f3c13415070dd480a3f35d8fc76f3d02180a407c1c812f79"
FILTER_FUNCTIONS = ["regmap_reg_in_ranges", "regmap_check_range_table",
                    "regmap_cached", "regmap_readable", "regmap_volatile", "regmap_precious",
                    "_regmap_read", "regmap_read"]
DEBUGFS_FUNCTIONS = ["regmap_calc_reg_len", "regmap_debugfs_free_dump_cache",
                     "regmap_printable", "regmap_debugfs_get_dump_start",
                     "regmap_calc_tot_len", "regmap_next_readable_reg", "regmap_read_debugfs"]
PLAN = {
    "schema": "mcp23017-debugfs-native-v1",
    "scope": "Unchanged Linux excerpts with native shims; no Linux kernel or I2C pins",
    "variants": ["old", "fixed"], "dump_modes": ["dump", "no_dump"],
    "events": ["event", "no_event"], "models": ["read_clears_irq", "nonclearing_mock"],
    "schedule": "Configure GPA0, inject one rise before dump, delay one queued IRQ handler until after dump",
    "controls": "No dump and no event for both source variants and both device interpretations",
    "acceptance": [
        "Old dump reads capture at 0x10, clears pending event and delivers zero notifications",
        "Fixed dump omits 0x10 and 0x12, preserves event and delivers exactly one notification",
        "No dump delivers one notification for both variants; no event delivers none",
        "All driver, map, and debugfs-cache native mutexes are released",
        "Old dump outputs identical bytes in clearing and nonclearing models but different IRQ effects",
        "Fixed source excludes capture using upstream precious table; handler bytes match old exactly",
    ],
    "limits": [
        "One predetermined event and delayed handler schedule, not concurrent kernel execution",
        "Bounded flat-cache shim seeded from authentic defaults plus configured GPINTEN",
        "Device reads are atomic 16-bit values in native mode; no byte-boundary timing evidence",
        "Nonclearing mock is deliberately inadequate and is not a hardware fix",
        "No new diagnosis or productivity advantage is established",
    ],
}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def function(source, name):
    pattern = r"^[A-Za-z_][A-Za-z_0-9 *\t]*\b" + re.escape(name) + r"\([^;{}]*?\)\n\{.*?^\}\n"
    found = list(re.finditer(pattern, source, re.M | re.S))
    if len(found) != 1:
        raise ValueError(f"Expected exactly one function {name}; found {len(found)}")
    return found[0].group(0)


def declaration(source, name):
    pattern = r"^static const struct [\w]+ " + re.escape(name) + r"(?:\[\])? = \{.*?^\};\n"
    found = re.findall(pattern, source, re.M | re.S)
    if len(found) != 1:
        raise ValueError("Expected one declaration " + name)
    return found[0]


def read_inputs(source_dir, license_path):
    payloads = {}
    for name, (revision, source_path, expected, filename) in SOURCES.items():
        raw = (source_dir / filename).read_bytes()
        if sha(raw) != expected:
            raise ValueError("Source hash mismatch: " + filename)
        payloads[name] = raw
    license_bytes = license_path.read_bytes()
    if sha(license_bytes) != LICENSE_SHA256:
        raise ValueError("Linux GPL-2.0 license hash mismatch")
    return payloads, license_bytes


def build_native(source_dir, license_path, output):
    """Build in a fresh directory; plan/source snapshots precede compilation."""
    payloads, license_bytes = read_inputs(Path(source_dir), Path(license_path))
    sources = {k: v.decode() for k, v in payloads.items()}
    for name in ["mcp_read", "mcp23s08_irq"]:
        if function(sources["before_driver"], name) != function(sources["after_driver"], name):
            raise ValueError("Driver helper differs between precious-table revisions: " + name)
    config = re.findall(r"^const struct regmap_config mcp23x17_regmap = \{.*?^\};", sources["after_driver"], re.M | re.S)
    if len(config) != 1 or any(item not in config[0] for item in [".val_bits = 16", ".reg_stride = 2", ".val_format_endian = REGMAP_ENDIAN_LITTLE", ".cache_type = REGCACHE_FLAT"]):
        raise ValueError("Unexpected source register-map configuration")
    constants = re.findall(r"^#define MCP_[A-Z]+[^\n]*\n", sources["after_driver"], re.M)
    decls = list(constants)
    for name in ["mcp23x17_defaults", "mcp23x17_volatile_range", "mcp23x17_volatile_table"]:
        decls.append(declaration(sources["after_driver"], name))
    for variant, label in [("old", "before_driver"), ("fixed", "after_driver")]:
        for name in ["mcp23x17_precious_range", "mcp23x17_precious_table"]:
            decls.append(declaration(sources[label], name).replace("mcp23x17_precious_", "mcp23x17_" + variant + "_precious_"))
    excerpts = {
        "declarations.inc": "\n".join(decls),
        "regmap.inc": function(sources["header"], "regmap_reg_in_range") + "\n" + "\n".join(function(sources["regmap"], n) for n in FILTER_FUNCTIONS),
        "debugfs.inc": "\n".join(function(sources["debugfs"], n) for n in DEBUGFS_FUNCTIONS),
        "driver.inc": "\n".join(function(sources["after_driver"], n) for n in ["mcp_read", "mcp23s08_irq"]),
    }
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    plan_raw = (json.dumps(PLAN, indent=2) + "\n").encode()
    (output / "plan.json").write_bytes(plan_raw)
    (output / "launcher.py").write_bytes(Path(__file__).read_bytes())
    (output / "mcp23x17_source.py").write_bytes(Path(__file__).with_name("mcp23x17_source.py").read_bytes())
    shutil.copyfile(SHIM, output / "shim.c")
    (output / "LICENSE.GPL-2.0").write_bytes(license_bytes)
    (output / "ATTRIBUTION.txt").write_text(
        "Linux driver excerpts: SPDX-License-Identifier: GPL-2.0-only.\n"
        "Linux regmap/debugfs: GPL-2.0; Copyright 2011 Wolfson Microelectronics plc;\n"
        "Author: Mark Brown <broonie@opensource.wolfsonmicro.com>.\n"
        "All original notices remain in complete source copies. Only precious-table\n"
        "declaration identifiers are renamed; function body bytes are unchanged.\n"
        "Native shims and launcher: GPL-2.0-only. Not a complete Linux build.\n")
    provenance = {}
    upstream = output / "upstream"
    upstream.mkdir()
    for label, raw in payloads.items():
        revision, source_path, digest, filename = SOURCES[label]
        (upstream / filename).write_bytes(raw)
        provenance[label] = dict(commit=revision, source_path=source_path, sha256=digest,
            url=f"https://raw.githubusercontent.com/torvalds/linux/{revision}/{source_path}")
    for filename, excerpt in excerpts.items():
        (output / filename).write_text(excerpt)
    compiler = shutil.which("cc")
    if not compiler:
        raise RuntimeError("A local cc compiler is required")
    binary = output / "native_debugfs"
    command = [compiler, "-std=gnu11", "-O0", "-Wall", "-Wextra", "-Werror",
               "-Wno-unused-parameter", "-Wno-sign-compare", "-Wno-pointer-sign", "-pthread",
               "-I", str(output), str(output / "shim.c"), "-o", str(binary)]
    manifest = dict(schema=PLAN["schema"], plan_sha256=sha(plan_raw), sources=provenance,
                    function_names=["regmap_reg_in_range"] + FILTER_FUNCTIONS + DEBUGFS_FUNCTIONS + ["mcp_read", "mcp23s08_irq"],
                    excerpts={k: sha(v.encode()) for k, v in excerpts.items()},
                    identical_handler_and_mcp_read=True, command=command,
                    shim_sha256=sha(SHIM.read_bytes()), launcher_sha256=sha(Path(__file__).read_bytes()),
                    license_sha256=sha(license_bytes),
                    compiler=subprocess.check_output([compiler, "--version"], text=True, timeout=10))
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    built = subprocess.run(command, capture_output=True, text=True, timeout=45)
    (output / "compile.log").write_text(built.stdout + built.stderr)
    built.check_returncode()
    manifest["binary_sha256"] = sha(binary.read_bytes())
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return binary, manifest


def run_matrix(binary, output):
    cases, traces = [], {}
    for variant, dump, event, model in itertools.product(PLAN["variants"], PLAN["dump_modes"], PLAN["events"], PLAN["models"]):
        key = (variant, dump, event, model)
        command = [str(binary), variant, dump, event, "native", model]
        result = subprocess.run(command, capture_output=True, text=True, timeout=5)
        stem = "-".join(key)
        (output / (stem + ".jsonl")).write_text(result.stdout)
        (output / (stem + ".stderr")).write_text(result.stderr)
        result.check_returncode()
        rows = [json.loads(x) for x in result.stdout.splitlines()]
        if not rows or rows[-1]["kind"] != "summary":
            raise ValueError("Missing native summary")
        traces[key] = rows
        cases.append(dict(variant=variant, dump=dump, event=event, model=model,
                          trace=stem + ".jsonl", trace_sha256=sha(result.stdout.encode()), summary=rows[-1]))
    checks = []
    def check(name, actual, expected):
        checks.append(dict(name=name, actual=actual, expected=expected, passed=actual == expected))
    for case in cases:
        s = case["summary"]
        expected_delivery = int(case["event"] == "event" and not (case["variant"] == "old" and case["dump"] == "dump" and case["model"] == "read_clears_irq"))
        stem = case["trace"][:-6]
        check(stem + ":notification", s["delivered"], expected_delivery)
        check(stem + ":released", [s["lock_held"], s["lock_acquisitions"]], [[0, 0, 0], s["lock_releases"]])
        check(stem + ":pending", s["irq_pending"], int(case["model"] == "nonclearing_mock" and case["event"] == "event"))
    for variant in PLAN["variants"]:
        rows = traces[(variant, "dump", "event", "read_clears_irq")]
        check(variant + ":dump physical reads", [r["register"] for r in rows if r["kind"] == "bus_read" and r["phase"] == "dump"], [14, 16] if variant == "old" else [14])
        check(variant + ":pending after dump", rows[-1]["after_dump_irq"], int(variant == "fixed"))
    dump_rows = [[r for r in traces[("old", "dump", "event", m)] if r["kind"] == "dump_output"][0] for m in PLAN["models"]]
    check("old dump same bytes across interpretations", dump_rows[0]["hex"], dump_rows[1]["hex"])
    check("old dump different IRQ effects", [r["irq_pending"] for r in dump_rows], [0, 1])
    report = dict(schema=PLAN["schema"], cases=cases, checks=checks, passed=all(x["passed"] for x in checks),
                  comparative_advantage_established=False, rtl_tested=False, full_linux_tested=False)
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=ROOT / "build/auto-regression-sources")
    parser.add_argument("--license", type=Path, default=ROOT / "build/application-search-20261002/Linux-GPL-2.0.txt")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--build-only", action="store_true")
    args = parser.parse_args()
    output = args.output.resolve()
    if (ROOT / "build").resolve() not in output.parents:
        parser.error("Output must be a fresh directory beneath this repository's build/")
    binary, manifest = build_native(args.source_dir, args.license, output)
    report = None if args.build_only else run_matrix(binary, output)
    print(json.dumps(dict(binary=str(binary), manifest=str(output / "manifest.json"),
                         cases=len(report["cases"]) if report else 0,
                         checks=len(report["checks"]) if report else 0,
                         passed=report["passed"] if report else None)))
    return 0 if report is None or report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
