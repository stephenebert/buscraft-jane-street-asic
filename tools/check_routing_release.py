#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run release RTL/gate tests locally against a clean committed flex-v3 source.

The supplied image is inspected and its installed runtime manifest is checked.
No image is fetched, no physical flow is run, and Docker must use a local Unix
socket. Failed output directories are retained and are never reused.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
TOP = 'tt_um_stephen_ebert_flex'
TESTS = {'both_engines_reach_upper_half_and_final_word',
         'stopped_clock_reset_invalidates_both_programs',
         'peer_loading_pause_and_fault_do_not_change_running_trace',
         'routes_permissions_and_conflict_preserve_peer',
         'stopped_clock_reset_restores_default_routes'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), 'Missing or linked input: ' + str(path))
    with path.open('rb') as stream:
        result = hashlib.sha256()
        for data in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(data)
    return result.hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def capture(command, cwd=ROOT):
    return subprocess.check_output(command, cwd=cwd, env={**os.environ,
        'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
        'GIT_NO_REPLACE_OBJECTS': '1'})


def snapshot(root=ROOT):
    require(not capture(['git', 'status', '--porcelain', '--untracked-files=all'], root).strip(),
            'Commit all source changes before running the release checks')
    commit = capture(['git', 'rev-parse', 'HEAD'], root).decode().strip()
    tree = capture(['git', 'rev-parse', 'HEAD^{tree}'], root).decode().strip()
    hashes = {}
    for record in capture(['git', 'ls-tree', '-rz', 'HEAD'], root).split(b'\0'):
        if not record:
            continue
        description, raw_name = record.split(b'\t', 1)
        mode, kind, _ = description.decode().split()
        name = raw_name.decode()
        require(kind == 'blob' and mode in ('100644', '100755') and
                not Path(name).is_absolute() and '..' not in Path(name).parts,
                'Unsupported tracked source: ' + name)
        path = root / name
        require(bool(path.stat().st_mode & stat.S_IXUSR) == (mode == '100755'),
                'Tracked source mode differs: ' + name)
        hashes[name] = sha(path)
    require(hashes, 'Empty source snapshot')
    return commit, tree, hashes


def inventory(output):
    result = {}
    for path in sorted(output.rglob('*')):
        require(not path.is_symlink(), 'Linked output: ' + str(path))
        if path.is_file() and path != output / 'report.json':
            result[str(path.relative_to(output))] = sha(path)
    return result


def xml_result(path):
    cases = list(ET.parse(path).iter('testcase'))
    require(len(cases) == len(TESTS), 'Expected all five submission tests: ' + str(path))
    require(not any(case.find(tag) is not None for case in cases
                    for tag in ('failure', 'error', 'skipped')),
            'Failed or skipped submission test: ' + str(path))
    require({case.get('name') for case in cases} == TESTS, 'Submission XML test names differ')
    return [case.get('name') for case in cases]


def expected_cell_models(root=ROOT):
    preflight = json.loads((root / 'results/pin_routing_release_evidence/physical/preflight.json').read_text())
    expected = {name.removeprefix('/assets/pdk/'): digest for name, digest in
                preflight['resolved_file_sha256'].items() if '/verilog/' in name}
    routed = json.loads((root / 'results/pin_routing_evidence/routed.json').read_text())
    for name, digest in routed['source_hashes'].items():
        if '/pdk/' in name and '/verilog/' in name:
            expected[name.split('/pdk/', 1)[1]] = digest
    return expected


def physical_inputs(physical, pdk):
    qualification = json.loads((ROOT / 'results/pin_routing_evidence/physical_qualification.json').read_text())
    netlist = physical / ('final/nl/' + TOP + '.nl.v')
    require(sha(netlist) == qualification['exports']['nl']['sha256'],
            'Gate netlist differs from the qualified routing export')
    models = sorted(path for library in ('sg13cmos5l_io', 'sg13cmos5l_stdcell')
                    for path in (pdk / 'ihp-sg13cmos5l/libs.ref' / library / 'verilog').glob('*.v'))
    actual = {str(path.relative_to(pdk)): sha(path) for path in models}
    require(actual == expected_cell_models(), 'PDK model set differs from qualified preflight/replay')
    return dict(netlist_sha256=sha(netlist), cell_model_sha256=actual,
                scope='Qualified pin-routing exported netlist and functional models; no SDF annotation.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--physical-run', required=True, type=Path)
    parser.add_argument('--pdk-root', required=True, type=Path)
    parser.add_argument('--image', required=True)
    parser.add_argument('--tt-tools', type=Path,
                        help='Optional pinned Tiny Tapeout checkout to record; not executed here')
    args = parser.parse_args()
    commit, tree, sources = snapshot()
    output = args.output.absolute()
    require(not output.exists(), 'Output must be a fresh directory')
    physical, pdk = args.physical_run.resolve(), args.pdk_root.resolve()
    binding = physical_inputs(physical, pdk)
    context = capture(['docker', 'context', 'show']).decode().strip()
    endpoint = capture(['docker', 'context', 'inspect', context, '--format',
                        '{{.Endpoints.docker.Host}}']).decode().strip()
    require(endpoint.startswith('unix://'), 'Only local Unix-socket Docker is supported; no remote/SSH Docker')
    docker = ['docker', '--context', context]
    image = json.loads(capture(docker + ['image', 'inspect', args.image]))[0]
    require(image['Os'] == 'linux' and image['Architecture'] == 'arm64' and
            re.fullmatch(r'sha256:[0-9a-f]{64}', image['Id']), 'Expected a local Linux ARM64 image')
    output.mkdir(parents=True)
    report = dict(schema='routing-release-checks-v1', status='running', source_commit=commit,
                  source_tree=tree, source_sha256=sources, checks=[], physical_binding=binding,
                  environment=dict(image_id=image['Id'], requested_image=args.image,
                      docker_context=context, endpoint=endpoint, platform='linux/arm64',
                      execution_network='none', source_readonly=True,
                      dependency_build='Supplied pre-existing image; freshness is not established by this runner.'),
                  limitations=['Functional gate replay uses no SDF; this is not a new physical flow.',
                               'No physical board, pad, package, power-integrity or silicon test.'])
    save(output / 'image-inspect.json', [image])
    save(output / 'source-manifest.json', sources)
    save(output / 'physical-binding.json', binding)
    save(output / 'report.json', report)
    if args.tt_tools:
        place = args.tt_tools.resolve()
        report['tt_tools'] = dict(path=str(place), commit=capture(['git', 'rev-parse', 'HEAD'], place).decode().strip(),
                                 scope='Provenance only; official parser/precheck is not executed by this runner.')
    for directory in ('rtl', 'gates', 'binding'):
        (output / directory).mkdir()

    def run(name, workdir, command, log):
        full = docker + ['run', '--rm', '--pull=never', '--platform', 'linux/arm64',
                         '--network=none', '--read-only', '--tmpfs', '/tmp:rw,exec',
                         '--mount', 'type=bind,src=' + str(ROOT) + ',dst=/work,readonly',
                         '--mount', 'type=bind,src=' + str(output) + ',dst=/checks',
                         '--mount', 'type=bind,src=' + str(physical) + ',dst=/physical,readonly',
                         '--mount', 'type=bind,src=' + str(pdk) + ',dst=/pdk,readonly',
                         '--env', 'PYTHONDONTWRITEBYTECODE=1', '--env', 'PYTHONUNBUFFERED=1',
                         '--env', 'PYTHONPATH=/work/test:/work', '--workdir', workdir,
                         image['Id']] + command
        print('Running ' + name, flush=True)
        with (output / log).open('w') as stream:
            completed = subprocess.run(full, stdout=stream, stderr=subprocess.STDOUT)
        row = dict(name=name, command=command, docker_command=full,
                   returncode=completed.returncode, log=log, log_sha256=sha(output / log))
        report['checks'].append(row)
        save(output / 'report.json', report)
        require(completed.returncode == 0, name + ' failed; see ' + str(output / log))
        return row

    try:
        preflight_code = ('import hashlib,json,pathlib; p=pathlib.Path("/opt/reviewer/runtime-manifest.json"); '
                          'print(json.dumps({"runtime_manifest_sha256":hashlib.sha256(p.read_bytes()).hexdigest(),'
                          '"installed_versions":json.loads(pathlib.Path("/opt/reviewer/installed-versions.json").read_text())},sort_keys=True))')
        run('runtime-preflight', '/checks', ['python', '-c', preflight_code], 'runtime-preflight.log')
        runtime = json.loads((output / 'runtime-preflight.log').read_text())
        require(runtime['runtime_manifest_sha256'] == sources['demo/reviewer/runtime-manifest.json'],
                'Installed runtime manifest differs from the committed recipe')
        report['environment']['runtime_manifest_sha256'] = runtime['runtime_manifest_sha256']
        row = run('promoted-source-binding', '/checks/binding',
                  ['python', '/work/tools/check_routing_submission.py'], 'binding/check.log')
        require(json.loads((output / row['log']).read_text())['status'] == 'passed', 'Submission binding failed')
        for kind in ('rtl', 'gates'):
            command = ['make', '-f', '/work/test/Makefile', 'PROJECT_ROOT=/work', 'HARDWARE_PROFILE=flex-v3',
                       'SIM_BUILD=/checks/' + kind + '/sim_build',
                       'COCOTB_RESULTS_FILE=/checks/' + kind + '/results.xml',
                       'CMD=/opt/oss-cad-suite/bin/iverilog', 'ICARUS_BIN_DIR=/opt/reviewer/icarus-bin']
            if kind == 'gates':
                command += ['GATES=yes', 'NETLIST=/physical/final/nl/' + TOP + '.nl.v', 'PDK_ROOT=/pdk']
            row = run('official-' + kind, '/checks/' + kind, command, kind + '/simulation.log')
            row['tests'] = xml_result(output / kind / 'results.xml')
            row['results_xml'] = kind + '/results.xml'
            row['results_xml_sha256'] = sha(output / row['results_xml'])
            # Simulator binaries are regenerable and not included in the release checks packet.
            shutil.rmtree(output / kind / 'sim_build')
        require(snapshot() == (commit, tree, sources), 'Source changed during release checks')
        require(physical_inputs(physical, pdk) == binding, 'Physical inputs changed during checks')
        report['sources_unchanged'] = True
        report['status'] = 'passed'
        report['omitted_outputs'] = ['rtl/sim_build/', 'gates/sim_build/ (regenerable compiled simulator files)']
    except BaseException as error:
        report['status'] = 'failed'
        report['error'] = str(error)
        raise
    finally:
        report['artifacts'] = inventory(output)
        save(output / 'report.json', report)
    print(str(output / 'report.json'), flush=True)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print('Release checks rejected: ' + str(error), file=sys.stderr)
        sys.exit(1)
