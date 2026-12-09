#!/usr/bin/env python3
"""Run tracked software regressions in isolated processes; report every omission.

This does not launch physical design, Linux/QEMU, or cocotb simulations. See
docs/release-regression.md for those separate evidence paths and dependencies.
"""

import sys

if sys.version_info < (3, 11):
    raise SystemExit("Release regression requires Python 3.11 or newer; rerun with python3.11+")

import argparse
import ast
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.reproduction_inputs import require_checkout
STARTUP = "demo/asic-startup/test_startup.py"
NATIVE_SESSION = "demo/eeprom-pico/test_session.py"
FIXTURE_CLI = {
    "fpga/ulx3s/test_build.py":
        "Initializes build_dir/suite_dir in CLI: --build-dir COMPLETED_BUILD --suite OSS_CAD_SUITE.",
    "fpga/ulx3s-mcp/test_build.py":
        "Initializes build_dir/suite_dir in CLI: --build-dir COMPLETED_BUILD --suite OSS_CAD_SUITE.",
    "experiments/io_timing_envelope/test_audit.py":
        "Initializes RUN/REF in CLI: RUN_DIRECTORY --reference REFERENCE_DIRECTORY.",
    "experiments/io_timing_envelope/test_verdict.py":
        "Initializes RUN/REF/PLAN/GOOD in CLI: RUN_DIRECTORY --reference REFERENCE_DIRECTORY.",
    "experiments/repair_routed/test_audit.py":
        "Initializes EVIDENCE in CLI: --evidence EVIDENCE_DIRECTORY --output RESULT_FILE.",
}


def file_hash(path):
    if not path.is_file():
        return None
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_snapshot(root, extra=()):
    """HEAD identifies the base; the file manifest identifies what was tested."""
    require_checkout(root, "Tracked-source regression provenance")
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0")
    names = {name for name in tracked if name}
    included = {(root / name).resolve().relative_to(root).as_posix() for name in extra}
    # The checkout may contain a newly added helper before its first commit.
    included.update(name for name in ('tools/reproduction_inputs.py',) if (root / name).is_file())
    return dict(
        base_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
        tracked_status_porcelain=subprocess.check_output(
            ["git", "status", "--porcelain=v1", "--untracked-files=no"], cwd=root, text=True),
        tracked_file_sha256={name: file_hash(root / name) for name in sorted(names)},
        explicitly_included_file_sha256={name: file_hash(root / name) for name in sorted(included - names)},
        runner_sha256=file_hash(Path(__file__)),
    )


def source_changes(before, after):
    changed = []
    for key in ("tracked_file_sha256", "explicitly_included_file_sha256"):
        left, right = before[key], after[key]
        changed.extend(name for name in sorted(set(left) | set(right))
                       if left.get(name) != right.get(name) or (name in left) != (name in right))
    for key in ("base_commit", "runner_sha256"):
        if before[key] != after[key]:
            changed.append(key)
    return sorted(set(changed))


def package_input(value, member_fields=()):
    """Bind a selected fixture without trusting paths outside its directory."""
    if not value:
        return dict(value=value, path=None, missing=True)
    path = Path(value).resolve()
    result = dict(value=value, path=str(path), missing=not path.exists())
    if path.is_dir():
        result["file_sha256"] = {str(p.relative_to(path)): file_hash(p)
                                 for p in sorted(path.rglob("*")) if p.is_file()}
    elif path.is_file():
        result["sha256"] = file_hash(path)
        try:
            document = json.loads(path.read_text())
            members = {}
            for field in member_fields:
                for name, expected in document.get(field, {}).items():
                    target = (path.parent / name).resolve()
                    if not target.is_relative_to(path.parent):
                        raise ValueError("Declared fixture member is outside its directory: " + name)
                    members[name] = dict(expected_sha256=expected, actual_sha256=file_hash(target))
            result["declared_members"] = members
        except (OSError, ValueError, AttributeError, TypeError) as error:
            result["manifest_error"] = str(error)
    return result


def dependencies(root):
    """Record the reused runtime and known native-source fixtures, not a rebuild."""
    packages = {}
    for name in ("pytest", "cocotb", "pyserial"):
        try:
            dist = importlib.metadata.distribution(name)
            files = {str(path): file_hash(Path(dist.locate_file(path)))
                     for path in dist.files or ()
                     if str(path).endswith((".py", ".so", ".dylib", "/METADATA"))}
            packages[name] = dict(version=dist.version, file_sha256=files)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = dict(missing=True)
    native = root / "build/auto-regression-sources"
    inputs = sorted(path for path in native.rglob("*") if path.is_file()) if native.is_dir() else []
    inputs.append(root / "build/application-search-20261002/Linux-GPL-2.0.txt")
    evidence_name = os.environ.get("BUSCRAFT_MICROPYTHON_EVIDENCE")
    evidence = Path(evidence_name).resolve() if evidence_name else None
    evidence_files = ({str(path.relative_to(evidence)): file_hash(path)
                       for path in sorted(evidence.rglob("*")) if path.is_file()}
                      if evidence and evidence.is_dir() else {})
    return dict(python=sys.version, executable=str(Path(sys.executable).resolve()),
                executable_sha256=file_hash(Path(sys.executable)), packages=packages,
                native_source_sha256={str(path.relative_to(root)): file_hash(path) for path in inputs},
                native_source_directory_present=native.is_dir(),
                controller_evidence=dict(path=str(evidence) if evidence else None,
                                         file_sha256=evidence_files),
                package_inputs={
                    "MCP_PACKAGE_NOTICES": package_input(os.environ.get("MCP_PACKAGE_NOTICES")),
                    "MCP_PACKAGE_BUILD_REPORT": package_input(os.environ.get(
                        "MCP_PACKAGE_BUILD_REPORT", str(root / "build/mcp23017-pico-build-02/report.json")),
                        ("firmware_sha256",)),
                    "MCP_PACKAGE_FPGA_RESULT": package_input(os.environ.get(
                        "MCP_PACKAGE_FPGA_RESULT", str(root / "build/ulx3s-mcp-build-02/result.json")),
                        ("artifact_sha256",)),
                },
                scope="Reused local runtime and native-source cache; no dependency rebuild or OS image capture.")


def candidate(name):
    path = Path(name)
    return (path.parts[0] in ("test", "demo", "experiments", "tools", "fpga")
            and path.suffix == ".py"
            and (path.name.startswith("test_") or path.name.endswith("_test.py")))


def classify(path, relative=None):
    """Never import a test to decide whether it requires a simulator."""
    if relative in FIXTURE_CLI:
        return "fixture_cli", FIXTURE_CLI[relative]
    tree = ast.parse(path.read_text(), filename=str(path))
    simulator, software = [], []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if any(isinstance(dec, ast.Call) and ast.unparse(dec.func) == "cocotb.test"
               for dec in node.decorator_list):
            simulator.append(node.name)
        elif node.name.startswith("test_"):
            software.append(node.name)
    if simulator and software:
        raise ValueError(f"Separate mixed pytest/cocotb cases before running: {path}")
    if simulator:
        return "simulator", "Cocotb DUT fixture; execute through its simulator runner."
    if software:
        return "pytest", None
    if path.parent.name == "test":
        raise ValueError(f"Unclassified top-level test module: {path}")
    return "fixture_cli", "Standalone experiment checker; needs its own fixture/output arguments."


def plan(root, extra=()):
    # Empty fixture repositories may have an index without a commit.
    if not (root / ".git").exists():
        raise ValueError("Tracked regression discovery requires a git clone; source ZIPs have no tracked file inventory")
    tracked = subprocess.check_output(["git", "ls-files", "-z", "--", "*.py"],
                                      cwd=root).decode().split("\0")
    names = {name for name in tracked if name and candidate(name)}
    for name in extra:
        resolved = (root / name).resolve()
        relative = resolved.relative_to(root).as_posix()
        if not candidate(relative) or not resolved.is_file():
            raise ValueError("Extra test must be a repository test module: " + name)
        names.add(relative)
    rows = []
    for name in sorted(names):
        path = root / name
        kind, reason = (("startup", None) if name == STARTUP else
                        ("native_session", None) if name == NATIVE_SESSION else classify(path, name))
        rows.append(dict(path=name, kind=kind, reason=reason,
                         sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                         tracked=name in tracked))
    if not rows:
        raise ValueError("No tracked tests found")
    return rows


def pytest_summary(path):
    tree = ET.parse(path)
    cases = list(tree.iter("testcase"))
    failures, errors, skips = [], [], []
    for case in cases:
        name = case.get("classname", "") + "::" + case.get("name", "")
        for tag, target in (("failure", failures), ("error", errors), ("skipped", skips)):
            for issue in case.findall(tag):
                target.append(dict(test=name, message=issue.get("message", "")))
    return dict(cases=len(cases), failures=failures, errors=errors, skips=skips,
                passed=len(cases) - len(failures) - len(errors) - len(skips))


def run_module(root, output, row, timeout):
    name = row["path"]
    directory = output / name.replace("/", "__").removesuffix(".py")
    directory.mkdir()
    env = os.environ.copy()
    for key in ("PYTHONHOME", "PYTHONOPTIMIZE", "PYTEST_ADDOPTS", "PYTEST_PLUGINS"):
        env.pop(key, None)
    env.update(PYTHONPATH=os.pathsep.join((str(root), str(root / "test"))),
               PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    if row["kind"] == "pytest":
        command = [sys.executable, "-B", "-m", "pytest", "-q", "-ra", name,
                   "-o", "addopts=", "-o", "python_files=test_*.py *_test.py",
                   "-p", "no:cacheprovider", "--junitxml=" + str(directory / "junit.xml")]
    elif row["kind"] == "startup":
        command = [sys.executable, "-B", name, "--output", str(directory / "startup")]
    else:
        command = [sys.executable, "-B", name, "--output", str(directory / "native-session")]
    result = dict(row, command=command, status="failed", log=str(directory / "run.log"))
    with (directory / "run.log").open("w") as stream:
        try:
            run = subprocess.run(command, cwd=root, env=env, stdout=stream,
                                 stderr=subprocess.STDOUT, timeout=timeout)
            result["returncode"] = run.returncode
        except subprocess.TimeoutExpired:
            result["error"] = "Timed out after %s seconds" % timeout
            return result
        except OSError as error:
            result["error"] = "Cannot start test process: " + str(error)
            return result
    try:
        if row["kind"] == "pytest":
            result.update(pytest_summary(directory / "junit.xml"))
        elif row["kind"] == "startup":
            report = json.loads((directory / "startup/report.json").read_text())
            cases = report["cases"]
            result.update(cases=len(cases), passed=sum(c["status"] == "passed" for c in cases),
                          failures=[c for c in cases if c["status"] != "passed"], errors=[], skips=[])
        else:
            report = json.loads((directory / "native-session/report.json").read_text())
            if (report.get("schema") != "eeprom-portable-c-session-v1"
                    or report.get("status") != "passed"
                    or report.get("compile_returncode") != 0
                    or report.get("sources_unchanged") is not True):
                raise ValueError("Native session report did not pass compilation, tests and source checks")
            for key in ("tests", "failures", "errors", "skips"):
                if type(report.get(key)) is not int or report[key] < 0:
                    raise ValueError("Missing or invalid native session count: " + key)
            result.update(cases=report["tests"],
                          passed=report["tests"]-report["failures"]-report["errors"]-report["skips"],
                          **{key: [{"message": "See native-session/tests.log"}] * report[key]
                             for key in ("failures", "errors", "skips")})
            if result["passed"] < 0:
                raise ValueError("Native session counts are inconsistent")
        if result["returncode"] == 0 and not result["failures"] and not result["errors"]:
            result["status"] = "incomplete" if result["skips"] or not result["cases"] else "passed"
    except (OSError, ValueError, KeyError, ET.ParseError) as error:
        result["error"] = "Missing or invalid test result: " + str(error)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New receipt directory")
    parser.add_argument("--include", action="append", default=[], help="Also test this untracked test module")
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--timeout", type=int, default=600, help="Seconds per isolated test module")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    require_checkout(ROOT, "Tracked-source regression")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    rows = plan(ROOT, args.include)
    selected = [r for r in rows if r["kind"] in ("pytest", "startup", "native_session")]
    excluded = [r for r in rows if r["kind"] not in ("pytest", "startup", "native_session")]
    source_before = source_snapshot(ROOT, args.include)
    report = dict(schema_version=2, status="planned", python=sys.version,
                  base_commit=source_before["base_commit"], source_before=source_before,
                  dependencies=dependencies(ROOT),
                  scope="Tracked software and standalone adapter RTL regressions, isolated by module; no cocotb/Linux/physical rerun.",
                  modules=rows, excluded=excluded, runs=[])
    def save():
        (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    save()
    print(f"Selected {len(selected)} modules; explicitly excluded {len(excluded)} simulator/fixture modules.", flush=True)
    if args.plan_only:
        return 0
    for row in selected:
        result = run_module(ROOT, output, row, args.timeout)
        report["runs"].append(result)
        save()
        print(f'{result["status"]}: {row["path"]} ({result.get("passed", 0)} passed)', flush=True)
    report["totals"] = {key: sum(r.get(key, 0) if key in ("cases", "passed") else len(r.get(key, []))
                                 for r in report["runs"])
                        for key in ("cases", "passed", "failures", "errors", "skips")}
    report["source_after"] = source_snapshot(ROOT, args.include)
    report["source_changes_during_run"] = source_changes(source_before, report["source_after"])
    report["status"] = ("passed" if not report["source_changes_during_run"]
                        and all(r["status"] == "passed" for r in report["runs"]) else "failed")
    save()
    print(json.dumps(dict(status=report["status"], **report["totals"])), flush=True)
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
