#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package and independently re-audit the short-pulse comparison observations.

Pack preserves the measured run, except generated simulator binaries and
caches. Verify checks archive membership and frozen inputs, then uses retained
source to rederive bus inputs, normalized public-pin observations, paired
audits and corruption controls. It does not rerun a simulator or Linux, and
does not verify omitted binary bytes, manufacture, or source authenticity.
Only restore project evidence whose retained Python source you trust: the
explicit verification operation imports that source in an isolated subprocess.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile


SCHEMA = "short-pulse-comparison-evidence-v1"
MANIFEST = "_evidence_manifest.json"
MAX_FILES = 2000
MAX_FILE_BYTES = 128 * 1024 * 1024
MAX_TOTAL_BYTES = 512 * 1024 * 1024
SOURCE_TOOL = "source/experiments/short_pulse_comparison/evidence.py"


def require(value, message):
    if not value:
        raise ValueError(message)


def read(path):
    return json.loads(Path(path).read_text())


def encoded(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def sha_bytes(value):
    return hashlib.sha256(value).hexdigest()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def safe(name):
    require(type(name) is str and name and "\\" not in name and "\x00" not in name,
            "invalid archive path")
    path = PurePosixPath(name)
    require(str(path) == name and not path.is_absolute() and ".." not in path.parts
            and "." not in path.parts and path != PurePosixPath("."), "unsafe archive path: " + name)
    return path


def excluded(name):
    path = PurePosixPath(name)
    if "__pycache__" in path.parts or "sim_build" in path.parts:
        return "generated cache/build directory"
    if path.name == "sim.vvp" or path.suffix in (".pyc", ".pyo"):
        return "generated simulator binary or Python cache"
    return None


def check_bindings(run):
    """Check the retained input/result identity graph without executing it."""
    declaration = read(run / "declaration.json")
    require(declaration.get("schema") == "short-pulse-comparison-declaration-v1" and
            declaration.get("phase") == "measured", "requires the declared measured run")
    frozen = declaration.get("frozen_inputs")
    require(type(frozen) is dict and frozen, "missing frozen input identities")
    for name, digest in frozen.items():
        safe(name)
        require(not excluded(name), "frozen input cannot be omitted: " + name)
        path = run / name
        require(path.is_file() and not path.is_symlink() and sha(path) == digest,
                "frozen input changed: " + name)
    source_map = read(run / "source-manifest.json")
    require(type(source_map) is dict and source_map, "missing retained source manifest")
    actual_sources = {path.relative_to(run / "source").as_posix(): sha(path)
                      for path in (run / "source").rglob("*") if path.is_file()}
    require(actual_sources == source_map, "retained source snapshot differs from manifest")
    for name in source_map:
        safe(name)
        require("source/" + name in frozen, "source was not frozen before execution: " + name)
    require(read(run / "preservation-before.json") == read(run / "preservation-after.json"),
            "baseline or earlier evidence changed")
    finish = read(run / "finish.json")
    require(finish.get("returncode") == 0 and finish.get("frozen_inputs_unchanged") is True and
            finish.get("baseline_and_prior_evidence_unchanged") is True,
            "execution did not complete with unchanged inputs and baseline")
    matrix = read(run / "matrix.json")
    require(type(matrix) is list and len(matrix) == 12, "requires the complete twelve-run matrix")
    identifiers = [spec["id"] for spec in matrix]
    require(len(set(identifiers)) == len(identifiers), "duplicate matrix id")
    for spec in matrix:
        safe(spec["id"])
        require(spec["arm"] in ("flex-v3", "tempo") and type(spec["isolated"]) is bool and
                spec["id"] == spec["arm"] + "/" + spec["case"] + "/" +
                ("isolated" if spec["isolated"] else "busy"), "inconsistent matrix identity")
    executions = read(run / "executions.json")
    require(type(executions) is list and [item["id"] for item in executions] == identifiers
            and all(item.get("returncode") == 0 for item in executions),
            "missing, reordered, or failed simulation receipts")
    pairs = {(spec["arm"], spec["case"]) for spec in matrix}
    require(len(pairs) == 6 and len({spec["case"] for spec in matrix}) == 3 and
            all({spec["isolated"] for spec in matrix if (spec["arm"], spec["case"]) == pair}
                == {False, True} for pair in pairs), "incomplete paired cases")
    aggregate = read(run / "audit.json")
    require(aggregate.get("status") == "qualified_tie" and len(aggregate.get("cases", [])) == 6,
            "missing qualified-tie aggregate audit")
    controls = read(run / "controls.json")
    require(controls.get("status") == "passed" and len(controls.get("cases", [])) == 6,
            "missing complete controls")
    return dict(frozen_input_files=len(frozen), source_files=len(source_map),
                matrix_runs=len(matrix), paired_cases=len(pairs))


REAUDIT = r'''
import json, pathlib, sys
root = pathlib.Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root/'source'))
from experiments.short_pulse_comparison import run as runner
from experiments.short_pulse_comparison import audit as observer
from experiments.short_pulse_comparison.test_audit import controls
def read(path):
    return json.loads(path.read_text())
def require(value, message):
    if not value:
        raise ValueError(message)
matrix = read(root/'matrix.json')
spec_by_id = {spec['id']:spec for spec in matrix}
case_inputs = {}
for case in sorted({spec['case'] for spec in matrix}):
    recording = read(root/'input-recordings'/(case+'.json'))
    derived = runner.extract(recording)
    require(derived == read(root/'inputs'/(case+'.json')), 'rederived input recording differs: '+case)
    lines, previous = [], 0
    for when, value in derived['events']:
        lines.append(str(when-previous)+' '+format(value,'02x')+chr(10))
        previous = when
    require(''.join(lines) == (root/'inputs'/(case+'.dat')).read_text(), 'stimulus DAT differs: '+case)
    case_inputs[case] = derived
normalized = {}
for spec in matrix:
    folder = root/spec['id']
    derived = runner.observations_from_csv(folder, spec)
    require(derived == read(folder/'observations.json'), 'raw CSV normalization differs: '+spec['id'])
    normalized[spec['id']] = derived
reports = []
control_reports = []
for spec in matrix:
    if spec['isolated']:
        continue
    identifier = spec['id']
    other = spec['arm']+'/'+spec['case']+'/isolated'
    busy, isolated = normalized[identifier], normalized[other]
    contract = read(root/identifier/'contract.json')
    isolated_contract = read(root/other/'contract.json')
    for current_spec, current_contract in ((spec,contract),(spec_by_id[other],isolated_contract)):
        require(current_contract == runner.contract_for(current_spec, case_inputs[current_spec['case']]),
                'contract differs from frozen stimulus derivation: '+current_spec['id'])
        require(current_contract['delay_ps'] == current_spec['delay_ps'] and
                current_contract['width_ps'] == current_spec['width_ps'] and
                current_contract['bit_period_ps'] == 6400000 and
                current_contract['payload_hex'] == '4952512052454144590d0a' and
                current_contract['expect_target'] == (not current_spec['isolated']),
                'contract differs from declared matrix: '+current_spec['id'])
        require('input_sha256' in current_contract and 'external_sha256' in current_contract,
                'contract lacks frozen external/bus input identity')
    reports.append(dict(id=identifier, busy=observer.audit(busy,isolated,contract),
                        isolated=observer.audit(isolated,isolated,isolated_contract)))
    control_reports.append(dict(id=identifier, controls=controls(busy,isolated,contract)))
require(reports == read(root/'audit.json')['cases'], 're-audited case results differ')
require(control_reports == read(root/'controls.json')['cases'], 'recomputed controls differ')
print(json.dumps(dict(status='passed', recordings_rederived=len(case_inputs),
    csv_traces_rederived=len(normalized), paired_audits=len(reports),
    corruption_control_cases=len(control_reports), cases=reports,
    controls=control_reports), sort_keys=True))
'''


def reaudited(run):
    result = subprocess.run([sys.executable, "-I", "-B", "-c", REAUDIT, str(run)],
                            capture_output=True, text=True, timeout=180)
    require(result.returncode == 0, "retained observation re-audit failed:\n" + result.stderr)
    report = json.loads(result.stdout)
    require(report.get("status") == "passed", "retained re-audit did not pass")
    return report


def pack(run, archive):
    run, archive = run.resolve(), archive.absolute()
    require(run.is_dir() and not archive.exists(), "run must exist and archive must be new")
    require(run not in archive.parents, "archive must be outside the retained run")
    binding = check_bindings(run)
    reaudited(run)
    selected, omitted = {}, []
    for path in sorted(run.rglob("*")):
        require(not path.is_symlink(), "refusing symlink in run: " + str(path))
        if path.is_dir():
            continue
        name = path.relative_to(run).as_posix()
        safe(name)
        require(name != MANIFEST and path.is_file(), "reserved/non-regular run file")
        reason = excluded(name)
        if reason:
            omitted.append(dict(path=name, bytes=path.stat().st_size, sha256=sha(path), reason=reason))
            continue
        size = path.stat().st_size
        require(size <= MAX_FILE_BYTES, "oversized retained file")
        selected[name] = path.read_bytes()
    require(len(selected) <= MAX_FILES and sum(map(len, selected.values())) <= MAX_TOTAL_BYTES,
            "retained evidence exceeds bounds")
    manifest = dict(schema=SCHEMA,
        files={name:dict(bytes=len(value),sha256=sha_bytes(value)) for name,value in selected.items()},
        omitted=omitted, binding=binding,
        limits=["No simulator or Linux rerun", "Omitted simulator/cache bytes are not rechecked",
                "Hashes establish packet consistency, not source authenticity",
                "Open-loop digital public-pin evidence, not new Linux or hardware evidence"])
    archive.parent.mkdir(parents=True, exist_ok=True)
    with archive.open("xb") as stream:
        with gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0) as zipped:
            with tarfile.open(fileobj=zipped, mode="w", format=tarfile.USTAR_FORMAT) as tar:
                for name, value in [(MANIFEST, encoded(manifest)), *selected.items()]:
                    info = tarfile.TarInfo(name)
                    info.size = len(value)
                    info.mode = 0o644
                    info.uid = info.gid = info.mtime = 0
                    info.uname = info.gname = ""
                    tar.addfile(info, io.BytesIO(value))
    require(check_bindings(run) == binding and
            all(sha(run/name) == item['sha256'] for name,item in manifest['files'].items()),
            "retained run changed during packing")
    return dict(schema=SCHEMA,status="packed",archive=str(archive),bytes=archive.stat().st_size,
                archive_sha256=sha(archive),files=len(selected),omitted_files=len(omitted),**binding)


def unpack(archive):
    with gzip.open(archive, "rb") as stream:
        payload = stream.read(MAX_TOTAL_BYTES + 16 * 1024 * 1024 + 1)
    require(len(payload) <= MAX_TOTAL_BYTES + 16 * 1024 * 1024, "archive exceeds extraction bound")
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as tar:
        members = tar.getmembers()
        require(1 < len(members) <= MAX_FILES + 1, "archive member count out of bounds")
        names = [member.name for member in members]
        require(len(names) == len(set(names)), "duplicate archive member")
        values = {}
        for member in members:
            safe(member.name)
            require(member.isfile() and 0 <= member.size <= MAX_FILE_BYTES, "unsafe archive member")
            stream = tar.extractfile(member)
            require(stream is not None, "unreadable archive member")
            values[member.name] = stream.read()
        content_end = max(member.offset_data + ((member.size + 511)//512)*512 for member in members)
        require(not any(payload[content_end:]), "nonzero data hidden after tar members")
    require(MANIFEST in values, "archive manifest missing")
    manifest = json.loads(values.pop(MANIFEST))
    require(manifest.get("schema") == SCHEMA and type(manifest.get("files")) is dict,
            "unsupported archive manifest")
    require(set(values) == set(manifest["files"]), "missing or extra archive member")
    require(sum(map(len, values.values())) <= MAX_TOTAL_BYTES, "retained bytes exceed limit")
    for name, value in values.items():
        identity = manifest["files"][name]
        require(type(identity) is dict and set(identity) == {"bytes","sha256"} and
                identity["bytes"] == len(value) and identity["sha256"] == sha_bytes(value),
                "retained member identity differs: " + name)
    return manifest, values


def verify(archive, output):
    archive, output = archive.resolve(), output.absolute()
    require(not output.exists(), "refusing existing restoration output")
    manifest, values = unpack(archive)
    output.mkdir(parents=True, exist_ok=False)
    run = output / "run"
    run.mkdir()
    for name, value in values.items():
        destination = run / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(value)
    binding = check_bindings(run)
    require(binding == manifest["binding"], "restored binding differs from manifest")
    audit = reaudited(run)
    result = dict(schema="short-pulse-comparison-restoration-v1",status="passed",
                  archive_sha256=sha(archive),files=len(values),**binding,
                  recordings_rederived=audit["recordings_rederived"],
                  csv_traces_rederived=audit["csv_traces_rederived"],
                  paired_audits=audit["paired_audits"],
                  corruption_control_cases=audit["corruption_control_cases"],
                  observation_reaudit_only=True,simulation_rerun=False,linux_rerun=False,
                  omitted_binaries_rechecked=False,source_authenticity_established=False)
    (output / "reaudit.json").write_bytes(encoded(audit))
    (output / "verification.json").write_bytes(encoded(result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    pack_parser = sub.add_parser("pack")
    pack_parser.add_argument("--run", type=Path, required=True)
    pack_parser.add_argument("--archive", type=Path, required=True)
    verify_parser = sub.add_parser("verify")
    verify_parser.add_argument("--archive", type=Path, required=True)
    verify_parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = pack(args.run,args.archive) if args.operation == "pack" else verify(args.archive,args.output)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
