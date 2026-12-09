#!/usr/bin/env python3
"""Package the bounded October 2 pre-silicon evidence; never execute experiments.

Run from a committed checkout with --evidence-root pointing to the existing local
repository cache. Uses only stdlib and Git, no network or device access.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = "results/presilicon_validation_20261002.json"
PACKAGER = "tools/package_presilicon_supplement.py"
PACKAGER_TEST = "test/test_package_presilicon_supplement.py"
FIXED_TIME = (2026, 10, 2, 0, 0, 0)
ENV = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
           GIT_NO_REPLACE_OBJECTS="1")
READING = (
    "README.md", "LICENSE", "NOTICE", "info.yaml", "docs/info.md",
    "docs/judges-brief.md", "docs/reviewer-walkthrough.md",
    "docs/presilicon-validation.md", "docs/archive/reviews/competition-readiness.md",
    "docs/reset-integration-review.md", "docs/archive/reviews/destructive-read-breakpoint-review.md",
    "docs/semantic-breakpoint-distinction.md", "docs/third-party-materials.md",
    "demo/reviewer/README.md", RECEIPT, PACKAGER, PACKAGER_TEST,
    "results/hosted_ci_retry_20261001.json", "results/reset_qualification_evidence.json",
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def safe_name(name):
    if not isinstance(name, str) or not name or "\\" in name or "\0" in name:
        raise ValueError(f"Unsafe path: {name!r}")
    p = PurePosixPath(name)
    if p.is_absolute() or any(x in ("", ".", "..") for x in name.split("/")):
        raise ValueError(f"Unsafe path: {name!r}")
    return p


def checked_file(root, name, expected=None):
    """Only regular local files contained in the declared root, never links."""
    p = root.joinpath(*safe_name(name).parts)
    cursor = root
    for part in safe_name(name).parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise ValueError(f"Symlink is not a regular evidence file: {name}")
    if not p.is_file() or not p.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Missing or escaped evidence file: {name}")
    data = p.read_bytes()
    if expected is not None:
        if not re.fullmatch(r"[0-9a-f]{64}", expected) or digest(data) != expected:
            raise ValueError(f"SHA-256 mismatch: {name}")
    return data


def git(root, *args):
    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=/dev/null", *args], cwd=root, env=ENV,
        stderr=subprocess.STDOUT)


def committed_blob(root, commit, name):
    safe_name(name)
    tree = git(root, "ls-tree", commit, "--", name).decode().strip()
    if not tree or tree.split()[0] not in ("100644", "100755"):
        raise ValueError(f"Missing or nonregular committed source: {name}")
    data = git(root, "show", f"{commit}:{name}")
    if checked_file(root, name) != data:
        raise ValueError(f"Selected source differs from committed HEAD: {name}")
    return data


def normalized_reference(name):
    # Old reports preserve the original laptop's absolute paths. Only their
    # explicit repository /build/ suffix is eligible for rebasing.
    if name.startswith("/"):
        prefix, sep, tail = name.partition("/build/")
        if not sep or "/build/" in tail:
            raise ValueError(f"Unrecognized historical absolute reference: {name}")
        return str(safe_name("build/" + tail))
    return str(safe_name(name))


class Payload:
    def __init__(self):
        self.files = {}
        self.origins = {}
        self.modes = {}

    def add(self, name, data, origin, mode=0o644):
        safe_name(name)
        if name in self.files:
            if self.files[name] != data:
                raise ValueError(f"Conflicting archive member: {name}")
            return
        self.files[name] = data
        self.origins[name] = origin
        self.modes[name] = mode

    def manifest(self):
        return {name: {"sha256": digest(data), "bytes": len(data),
                       "origin": self.origins[name], "mode": oct(self.modes[name])}
                for name, data in sorted(self.files.items())}


def write_zip(path, files, modes=None):
    """Fixed ordering, metadata and compression make repeated local runs identical."""
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=9) as archive:
        for name, data in sorted(files.items()):
            safe_name(name)
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | (modes or {}).get(name, 0o644)) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data, compresslevel=9)
    verify_zip(path, files)


def verify_zip(path, files):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or set(names) != set(files):
            raise ValueError("Duplicate or unexpected ZIP members")
        for name in names:
            safe_name(name)
            if archive.read(name) != files[name]:
                raise ValueError(f"ZIP content mismatch: {name}")
        if archive.testzip() is not None:
            raise ValueError("ZIP CRC failure")


def readme(commit, receipt, mapped, cdc):
    return f"""# Pre-silicon evidence supplement: October 2, 2026

This is a saved-review supplement from source `{commit}`, not a new simulation,
a fabrication submission, or a replacement for the previous release packages.
No hardware purchase or physical prototype is planned. Start with
[the validation summary](source/docs/presilicon-validation.md) and
[the judge’s brief](source/docs/judges-brief.md).

## What the evidence establishes

* The exact routed CMOS5L netlist passes 17 MCP23017 scenarios and 469 checks;
  all 17 traces match the earlier RTL experiment. The independent audit passes
  1,271 checks and rejects 16 corruptions. Ordinary effect-aware baselines tie.
  Read the [mapped report](evidence/build/mcp23017-gate-replay-02/report.json),
  [completion receipt](evidence/build/mcp23017-gate-replay-02/validation.json) and
  [independent audit](evidence/build/mcp23017-gate-replay-02-audit/audit.json).
* Five mapped input synchronizer chains pass structural review and 30 explicit
  min/max timing paths across three Liberty corners, using nominal RC.
  Read the [synchronizer review](evidence/build/presilicon-cdc-review-06/report.json).
* The existing October 1 hosted layout passes 28 physical checks, nine official
  prechecks and 15 functional gate tests. Its tested commit remains
  `{receipt['existing_hosted_evidence']['tested_commit']}`. Production input
  hashes match the committed source mirror; no new layout was run.
  Read the [hosted physical audit](evidence/build/hosted-ci-retry-20261001/gds/audit.json).
* The SDF probe finds a real tool limit: Icarus applies selected cell delays but
  does not detect the deliberate setup violation (TIMINGCHECK unsupported).
  Historical whole-netlist timeouts are inconclusive, not proof of a chip fault.
  Read the [SDF capability result](evidence/build/sdf-capability-01/report.json).

## Runtime and source identities

The MCP mapped replay was measured from `{mapped['source_commit']}` plus the
source hashes in its report; the then-uncommitted experimental scripts are now
bound to this package's committed reading copy. Python
`{mapped['versions']['python'].splitlines()[0]}`, cocotb
`{mapped['versions']['cocotb']}` and the exact native compiler/tool identities
remain in that report and the Icarus version log. The native Linux excerpts use
explicit shims, not a booted kernel. CDC used existing native OpenSTA
`{cdc['runtime']['version']}`; its binary hash is in the recorded inputs.
The PDK revision is `2bbec755dc67ca3db0261c3d6163e15735d66710`.
`PROVENANCE.json` binds all checked references and explicit exclusions.

## Archive layout and preservation

`evidence/` retains repository-relative paths under `build/` and `results/`.
Reports and logs are byte-identical to the original measurements, including
historical absolute paths; do not rewrite or execute those paths. Selected
current GDS, LEF, netlist, SDC, DEF, metrics and nominal SPEF are under the hosted
run's `final/` directory and cross-checked against its preserved download ZIP.
Failed preparatory reports remain visible and labeled. Those earlier failures
were checker/tool preparation problems, not silently discarded chip results.

`source/` is an exact committed source mirror, not a runnable checkout or full
history. Some cross-links lead to files available only in the complete project.
To reproduce, use the complete repository at the source commit above, read the
three experiment READMEs, and provide their pinned PDK/tool/reference caches.
No executable toolchain, simulator binaries, generated Linux source excerpts,
PDK cell models/Liberty libraries, large VCD, prior source snapshots or full
physical-flow ZIP is bundled. `PROVENANCE.json` records verified but excluded
artifact hashes. This package independently verifies saved bytes, not a fresh
reproduction of numerical results. Complete prior packages remain untouched.

The layout incorporates IHP cells; preserve `notices/IHP-PDK-LICENSE` and
`notices/ATTRIBUTION.md`. Project LICENSE/NOTICE apply to authored material.
The Linux experiment's attribution/license are retained for context; its
upstream source and compiled helper are excluded from this supplement.

## Limits and next fabrication gate

These are finite digital tests and block-level extracted static timing, not
proof of analog metastability/MTBF, arbitrary reset/input phases, full SDF
sequential checks, RC extremes, workload-qualified power integrity, final
shuttle pads/package integration, or physical chip operation. The 20 MHz target
and declared I/O/handshake assumptions remain essential. Final shuttle
clock/reset/enable/SDK acceptance still needs integration review when finalized;
actual silicon is measured only after fabrication. No uniqueness theorem,
practical superiority, selection probability or award is established.

`MANIFEST.json` hashes every other ZIP member; external `report.json` hashes the
ZIP. Packaging uses local files only and publishes nothing. SHA-256 integrity
is not a trusted third-party attestation. No parts, SSH, GPU or board access is
involved. Existing unrelated working files are not included.
"""


def collect(root, evidence_root, commit):
    payload = Payload()
    verified = {}
    excluded = {}
    source = set(READING)
    receipt = json.loads(committed_blob(root, commit, RECEIPT))
    if receipt['status'] != 'bounded_digital_checks_complete_with_recorded_limits':
        raise ValueError("Unexpected pre-silicon receipt status")

    def verify(name, expected, include=False, origin=None):
        name = normalized_reference(name)
        base = evidence_root if name.startswith('build/') else root
        data = checked_file(base, name, expected)
        prior = verified.get(name)
        if prior and prior != expected:
            raise ValueError(f"Conflicting reference hash: {name}")
        verified[name] = expected
        if include:
            payload.add('evidence/' + name, data, origin or 'recorded SHA-256')
            excluded.pop(name, None)
        elif 'evidence/' + name not in payload.files:
            excluded[name] = expected
        return data

    records = {}
    for label, item in receipt['records'].items():
        records[label] = json.loads(verify(item['path'], item['sha256'], True,
                                          'committed October 2 receipt'))
    for name, sha in receipt['experiment_sources_sha256'].items():
        verify(name, sha)
        source.add(name)
    mapped, cdc, sdf = (records[x] for x in ('mapped', 'cdc', 'sdf'))
    for report, key in ((mapped, 'input_sha256'), (cdc, 'inputs'),
                        (sdf, 'input_sha256'), (records['sdf_historical'], 'inputs'),
                        (records['cdc_tests'], 'source_sha256')):
        for name, sha in report[key].items():
            verify(name, sha)
            if not normalized_reference(name).startswith('build/'):
                source.add(name)
    for name, sha in mapped['tools'].items():
        verify(name, sha)
    for name, sha in records['mapped_audit']['original_sha256'].items():
        verify(name, sha)
    for name, sha in records['mapped_audit']['code_sha256'].items():
        verify(name, sha)
        source.add(name)
    for row in records['hosted']['physical_audit']['results']['inputs']:
        verify(row['path'], row['tested_sha256'])
        source.add(row['path'])

    mapped_dir = str(PurePosixPath(receipt['records']['mapped']['path']).parent)
    allowed = {'plan.json', 'results.xml', 'observations.json', 'source_hashes.json',
               'iverilog-version.txt', 'simulation.log', 'native/manifest.json',
               'native/ATTRIBUTION.txt', 'native/LICENSE.GPL-2.0'}
    for name, sha in mapped['artifacts'].items():
        safe_name(name)
        keep = name in allowed or (name.startswith('traces/') and name.endswith('.json'))
        verify(mapped_dir + '/' + name, sha, keep)
    audit_log = mapped_dir + '/receipt-audit.log'
    verify(audit_log, records['mapped_completion']['audit_command']['log_sha256'], True)
    for key in ('replay_report', 'audit'):
        item = records['mapped_completion'][key]
        verify(item['path'], item['sha256'], True)

    cdc_dir = str(PurePosixPath(receipt['records']['cdc']['path']).parent)
    for corner, result in cdc['corners'].items():
        safe_name(corner)
        for name, sha in result['files'].items():
            verify(cdc_dir + '/' + corner + '/' + name, sha, True)
    verify('build/presilicon-cdc-review-checks-01/tests.log',
           records['cdc_tests']['log_sha256'], True)
    for name, sha in sdf['artifacts'].items():
        verify('build/sdf-capability-01/' + name, sha, name != 'probe.vvp')

    retained = []
    for item in receipt['retained_attempts']:
        for path in item.get('paths', [item.get('path')]):
            name = str(safe_name(path + '/report.json'))
            data = checked_file(evidence_root, name)
            payload.add('evidence/' + name, data, 'retained failure; hash recorded at packaging')
            retained.append({'path': name, 'sha256': digest(data), 'reason': item['reason']})
    for label, run in records['sdf_historical']['runs'].items():
        for kind in ('compile', 'simulation'):
            verify(f'build/sdf-feasibility-01/{label}-{kind}.log',
                   run[kind + '_log_sha256'], True)

    # Extract only a previously attributed PDK license, not dependency caches.
    qualification = json.loads(committed_blob(root, commit, 'results/reset_qualification_evidence.json'))
    archive_record = qualification['archive']
    verify(archive_record['path'], archive_record['sha256'])
    with zipfile.ZipFile(evidence_root / archive_record['path']) as archive:
        license_name = 'build/physical-closure-tools/pdk/LICENSE'
        if archive.namelist().count(license_name) != 1:
            raise ValueError('Missing or duplicate archived PDK license')
        payload.add('notices/IHP-PDK-LICENSE', archive.read(license_name),
                    'verified qualification ZIP:' + license_name)
    payload.add('notices/ATTRIBUTION.md', (
        '# Layout attribution\n\nProject design: Stephen Ebert; preserve root LICENSE/NOTICE.\n'
        'Generated CMOS5L views incorporate IHP Open PDK standard cells.\n'
        'Copyright 2025 IHP PDK Authors; Apache-2.0 (IHP-PDK-LICENSE).\n'
        'PDK revision: 2bbec755dc67ca3db0261c3d6163e15735d66710.\n'
        'No complete PDK source cache, vendor libraries, simulator or physical-tool binaries are bundled.\n'
        'The committed source mirror retains an attributed PDK-derived diagnostic rule; see source/NOTICE.\n'
    ).encode(), 'generated attribution')

    hosted = records['hosted']
    for key in ('physical_audit', 'physical_downloads'):
        item = hosted[key]
        verify(item['path'], item['sha256'], True)
    layout_prefix = 'build/hosted-ci-retry-20261001/gds/GDS_logs/'
    layout_archive = layout_prefix[:-1] + '.zip'
    with zipfile.ZipFile(evidence_root / layout_archive) as archive:
        for name, sha in cdc['inputs'].items():
            if name.startswith(layout_prefix + 'runs/wokwi/final/') or name == layout_prefix + 'runs/wokwi/resolved.json':
                member = name[len(layout_prefix):]
                if archive.namelist().count(member) != 1 or digest(archive.read(member)) != sha:
                    raise ValueError(f'Layout/archive mismatch: {member}')
                verify(name, sha, True, 'CDC input and verified hosted GDS_logs ZIP member')
    for name, sha in cdc['inputs'].items():
        if name.endswith('/results.xml'):
            verify(name, sha, True)

    # Required current inputs must be committed and unchanged. Other reading
    # files come solely from Git, deliberately excluding unrelated working edits.
    for name in sorted(source):
        committed_blob(root, commit, name)
    source_hashes = {}
    with tarfile.open(fileobj=io.BytesIO(git(root, 'archive', '--format=tar', commit))) as archive:
        for member in archive.getmembers():
            if member.isdir():
                continue
            safe_name(member.name)
            if not member.isfile():
                raise ValueError(f'Nonregular committed source: {member.name}')
            data = archive.extractfile(member).read()
            payload.add('source/' + member.name, data, 'committed source:' + commit,
                        0o755 if member.mode & 0o111 else 0o644)
            if excluded.get(member.name) == digest(data):
                excluded.pop(member.name)
            source_hashes[member.name] = digest(data)
    for name in ('LICENSE', 'NOTICE'):
        payload.add(name, payload.files['source/' + name], 'committed project notice')
    payload.add('README.md', readme(commit, receipt, mapped, cdc).encode(), 'generated scope and navigation')
    provenance = {
        'schema': 'presilicon-supplement-provenance-v1', 'source_commit': commit,
        'source_reading_sha256': source_hashes, 'verified_references_sha256': verified,
        'verified_but_excluded_sha256': excluded, 'retained_failures': retained,
        'measurement_receipt': RECEIPT, 'new_simulation_or_layout': False,
        'scope': 'Exact saved reports and selected review artifacts; committed source mirror, not a rerun kit.',
    }
    payload.add('PROVENANCE.json', json_bytes(provenance), 'generated provenance')
    manifest = {'schema': 'presilicon-supplement-manifest-v1',
                'source_commit': commit, 'files': payload.manifest()}
    payload.add('MANIFEST.json', json_bytes(manifest), 'generated manifest (not self-hashed)')
    return payload, provenance


def package(root, evidence_root, output):
    if output.exists() or output.is_symlink():
        raise ValueError('Output already exists; choose a fresh directory')
    commit = git(root, 'rev-parse', '--verify', 'HEAD').decode().strip()
    committed_blob(root, commit, PACKAGER)
    committed_blob(root, commit, PACKAGER_TEST)
    payload, provenance = collect(root, evidence_root, commit)
    # Inputs are fully checked before any output is created.
    output.mkdir(parents=True, exist_ok=False)
    archive = output / ('protocol-emulator-presilicon-supplement-' + commit[:12] + '.zip')
    write_zip(archive, payload.files, payload.modes)
    report = {
        'schema': 'presilicon-supplement-package-v1', 'status': 'passed',
        'source_commit': commit, 'archive': {'file': archive.name,
        'sha256': digest(archive.read_bytes()), 'bytes': archive.stat().st_size,
        'members': len(payload.files), 'all_bytes_and_crc_verified': True},
        'verified_reference_count': len(provenance['verified_references_sha256']),
        'excluded_reference_count': len(provenance['verified_but_excluded_sha256']),
        'source_reading_file_count': len(provenance['source_reading_sha256']),
        'new_simulations': False, 'new_place_and_route': False,
        'published': False, 'hardware_accessed': False,
    }
    (output / 'report.json').write_bytes(json_bytes(report))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence-root', type=Path, default=ROOT)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    report = package(ROOT, args.evidence_root.resolve(), args.output_dir.absolute())
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
