#!/usr/bin/env python3
"""Check an isolated 8x4 run using the existing physical, gate and official layout checks."""
import argparse
import ast
import fcntl
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

from run_layout import ROOT, TOP, TECH, PDK, PINS, require, sha, write

REVIEWER = 'sha256:01733e69129dc72ff159de855c57b7a88355bb4c4258a1499ffedd4902372f43'
CORNERS = ['nom_fast_1p32V_m40C', 'nom_slow_1p08V_125C', 'nom_typ_1p20V_25C']
PRECHECK_CASES = {'KLayout pin label overlapping drawing', 'KLayout SG13CMOS5L DRC', 'KLayout zero area',
                  'KLayout Checks', 'Pin check', 'Boundary check', 'Layer check', 'Cell name check',
                  'Analog pin check', 'Verilog syntax check'}


def read(path):
    return json.loads(path.read_text())


def execute(command, log, **options):
    with log.open('x') as stream:
        result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, **options)
    require(result.returncode == 0, f'{log.name} reports return code {result.returncode}')


def exports(run):
    base = run / 'run/final'
    paths = {'netlist': base / 'nl' / (TOP + '.nl.v'), 'gds': base / 'gds' / (TOP + '.gds'),
             'lef': base / 'lef' / (TOP + '.lef'), 'sdc': base / 'sdc' / (TOP + '.sdc')}
    return paths


GATE_MODELS = {
    'sg13cmos5l_io.v': 'ae986803821a9d6c3af9c221c33c3aa58ca23c283d3ad93ed4b3a2c45d6ccb4d',
    'sg13cmos5l_stdcell.v': '485945f1b167daa68354548f46c95bdbff7d931516fc5b4edd47f2e2cd555735',
    'sg13cmos5l_udp.v': '5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055',
}


def native_gate(stage, pdk):
    cocotb_version = version('cocotb')
    require(cocotb_version == '2.0.1', 'install the pinned cocotb from test/requirements.txt')
    env = {k: os.environ[k] for k in ('HOME', 'PATH', 'TMPDIR', 'LANG') if k in os.environ}
    env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + env.get('PATH', os.defpath)
    compiler = shutil.which('iverilog', path=env['PATH'])
    require(compiler, 'iverilog must be on PATH')
    compiler = Path(compiler).resolve()
    # The OSS CAD Suite vvp launcher replaces PYTHONHOME. Its executable
    # in libexec can embed the caller's pinned cocotb environment directly.
    runtime = compiler.parent.parent / 'libexec/vvp'
    if not runtime.is_file():
        runtime = compiler.with_name('vvp')
    require(runtime.is_file(), 'vvp must be installed alongside iverilog')
    tools = {'python': sys.executable, 'cocotb': cocotb_version}
    versions = []
    for name, tool in [('iverilog', compiler), ('vvp', runtime)]:
        result = subprocess.check_output([tool, '-V'], text=True, stderr=subprocess.STDOUT)
        identity = result.splitlines()[0]
        match = re.fullmatch(r'Icarus Verilog(?: runtime)? version ((?:13|14)\.0)(?: .*)?', identity)
        require(match, f'unsupported {name}: {identity}')
        versions.append(match[1])
        tools[name] = {'path': str(tool), 'version': identity, 'sha256': sha(tool)}
    require(versions[0] == versions[1], 'Icarus compiler and runtime versions differ')
    cmd = ['make', '-C', str(stage), 'SIM=icarus', 'GATES=yes', 'HARDWARE_PROFILE=flex-v3',
           'BUSCRAFT_CLOCK_PERIOD_PS=25000', f'PDK_ROOT={pdk}', f'PYTHON_BIN={sys.executable}',
           f'CMD={compiler}', f'ICARUS_BIN_DIR={runtime.parent}']
    return cmd, env, tools


def gate_container(out, pdk):
    binaries = out / 'icarus'
    binaries.mkdir()
    compiler = binaries / 'iverilog'
    compiler.write_text('#!/bin/sh\nexec /opt/oss-cad-suite/bin/iverilog "$@"\n')
    compiler.chmod(0o755)
    (binaries / 'vvp').symlink_to('/opt/reviewer/icarus-bin/vvp')
    return ['docker', 'run', '--rm', '--network', 'none', '--pull', 'never', '--cpus', '2',
           '-v', f'{out}:/repo', '-v', f'{pdk}:/pdk:ro', '-e', 'PDK_ROOT=/pdk', '-e', 'GATES=yes',
           '-w', '/repo/test', '--entrypoint', 'bash', REVIEWER, '-c',
           'export PATH=/opt/reviewer/icarus-bin:/usr/local/bin:/opt/oss-cad-suite/bin:$PATH; '
           'iverilog -V; cocotb-config --version; exec make ICARUS_BIN_DIR=/repo/icarus']


def gate(out, assets, sources, native=False, final=False):
    pdk = assets / 'official-pdk'
    netlist = sources['netlist']
    stage = out / 'test'
    stage.mkdir()
    for name in ('Makefile', 'flex_submission_tb.v', 'test_flex_submission.py', 'test_routing_submission.py',
                 'test_buscraft_submission.py', 'build_clock.py', 'requirements.txt'):
        shutil.copyfile(ROOT / 'test' / name, stage / name)
    staged = stage / 'gate_level_netlist.v'
    shutil.copyfile(netlist, staged)
    netlist_sha256 = sha(staged)
    models = [file for library in ('sg13cmos5l_io', 'sg13cmos5l_stdcell')
              for file in sorted((pdk / TECH / 'libs.ref' / library / 'verilog').glob('*.v'))]
    model_hashes = {str(p.relative_to(pdk)): sha(p) for p in models}
    require((pdk / TECH / 'SOURCES').read_text().split() == ['IHP-Open-PDK', PDK], 'wrong gate PDK')
    require(len(models) == len(GATE_MODELS) and {p.name: model_hashes[str(p.relative_to(pdk))] for p in models} == GATE_MODELS,
            'gate models differ from the qualified PDK')
    if native:
        cmd, env, runtime = native_gate(stage, pdk)
    else:
        cmd = gate_container(out, pdk)
        env = None
        runtime = {'image': REVIEWER}
    write(out / 'inputs.json', {'command': cmd, 'runtime': runtime, 'models': model_hashes,
          'netlist_sha256': netlist_sha256, 'test_sha256': {p.name: sha(p) for p in stage.iterdir()}})
    execute(cmd, out / 'gate.log', env=env)
    execute([sys.executable, ROOT / 'tools/check_rtl_test_results.py', stage / 'results.xml',
             '--profile', 'flex-v3'], out / 'manifest-check.log')
    require(sha(staged) == sha(netlist) == netlist_sha256, 'netlist changed during the gate tests')
    write(out / 'result.json', {'status': 'passed', 'netlist_sha256': netlist_sha256, 'bound_to_final_export': final,
          'execution_source': 'final_export' if final else 'producer_stage', 'inputs_sha256': sha(out / 'inputs.json'),
          'cases': [i.get('name') for i in ET.parse(stage / 'results.xml').iter('testcase')],
          'xml_sha256': sha(stage / 'results.xml'), 'mode': 'functional, no SDF',
          'counts': {'passed': 6, 'failures': 0, 'errors': 0, 'skipped': 0}})


def precheck(run, out, assets, sources, native=False):
    upstream = assets / 'upstream/tt'
    require(subprocess.check_output(['git', '-C', upstream, 'rev-parse', 'HEAD'], text=True).strip() == PINS['tt'],
            'precheck sources differ')
    tt = out / 'tt'
    shutil.copytree(upstream, tt, ignore=shutil.ignore_patterns('.git', '__pycache__'))
    package = out / 'submission'
    package.mkdir()
    shutil.copyfile(run / 'project/info.yaml', package / 'info.yaml')
    for name, ext in [('gds', '.gds'), ('lef', '.lef'), ('netlist', '.v')]:
        shutil.copyfile(sources[name], package / (TOP + ext))
    pdk = assets / 'official-pdk'
    python = assets / 'check-env/bin/python'
    if native:
        executable = assets / 'native-klayout-0308/klayout.app/Contents/MacOS/klayout'
        distribution = read(assets / 'native-klayout-0308/distribution.json')
        require(distribution['sha256'] == '9fda482f17cf69092d3a647c065f983343003eb1fc1856477f63a5c3ba56f633'
                and sha(executable) == '83777791249df1439936de0dd203e66009e90bf516ad05a752c75ea7d88d216d',
                'native KLayout publisher package/executable differs')
        version = subprocess.check_output([executable, '-v'], text=True).strip()
        require(version == 'KLayout 0.30.8', 'native KLayout version differs')
        runner = [str(executable)]
        provenance = {'platform': 'macOS arm64', 'version': version, 'binary_sha256': sha(executable),
                      'distribution': distribution}
    else:
        image = (assets / 'precheck-runtime-01/local-image.txt').read_text().strip()
        require(re.fullmatch(r'sha256:[0-9a-f]{64}', image), 'missing local Nix runtime image')
        executable = (assets / 'precheck-runtime-01/cli.txt').read_text().splitlines()[0]
        require(executable == '/nix/store/vh04crlv3qbvpb9bfp4z9rx3pzki8bpk-klayout-0.30.8/bin/klayout',
                'Nix runtime differs from the pinned KLayout build')
        runner = ['docker', 'run', '--rm', '--pull', 'never', '--network', 'none', '--cpus', '2',
                  '--mount', f'type=bind,source={out},target={out}',
                  '--mount', f'type=bind,source={pdk},target={pdk},readonly',
                  '--workdir', str(tt / 'precheck'), '--entrypoint', executable, image]
        provenance = {'platform': 'linux arm64, Nix', 'image': image, 'executable': executable}
    wrappers = out / 'bin'
    wrappers.mkdir()
    if native and not shutil.which('nproc'):
        cpu_count = subprocess.check_output(['/usr/sbin/sysctl', '-n', 'hw.activecpu'], text=True).strip()
        require(cpu_count.isdecimal() and int(cpu_count) > 0, 'native active CPU count is unavailable')
        nproc = wrappers / 'nproc'
        nproc.write_text('#!/bin/sh\nexec /usr/sbin/sysctl -n hw.activecpu\n')
        nproc.chmod(0o755)
        provenance['nproc'] = {'command': '/usr/sbin/sysctl -n hw.activecpu',
                               'reported': int(cpu_count), 'adapter_sha256': sha(nproc)}
    wrapper = wrappers / 'klayout'
    wrapper.write_text('#!/usr/bin/env python3\nimport os, sys\ncmd = ' + repr(runner) +
                       ' + sys.argv[1:]\nos.execvp(cmd[0], cmd)\n')
    wrapper.chmod(0o755)
    env = dict(os.environ, PDK=TECH, PDK_ROOT=str(pdk), PYTHONDONTWRITEBYTECODE='1',
               PATH=str(wrappers) + ':' + str(python.parent) + ':' + os.environ['PATH'])
    cmd = [str(python), 'precheck.py', '--gds', str(package / (TOP + '.gds')), '--tech', TECH]
    write(out / 'inputs.json', {'command': cmd, 'klayout_command': runner, 'klayout_runtime': provenance,
          'drc_deck_sha256': sha(pdk / TECH / 'libs.tech/klayout/tech/drc/ihp-sg13cmos5l.drc'),
          'precheck_revision': PINS['tt'],
          'inputs': {p.name: sha(p) for p in package.iterdir()},
          'checker': sha(tt / 'precheck/precheck.py'), 'python_requirements': sha(tt / 'precheck/requirements.txt')})
    with (out / 'precheck.log').open('x') as log:
        proc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, cwd=tt / 'precheck')
    results = tt / 'precheck/reports/results.xml'
    write(out / 'exit.json', {'returncode': proc.returncode})
    cases = list(ET.parse(results).iter('testcase'))
    require(len(cases) == len(PRECHECK_CASES) and {c.get('name') for c in cases} == PRECHECK_CASES,
            'precheck cases missing')
    counts = {'passed': sum(not list(c) for c in cases), 'errors': sum(c.find('error') is not None for c in cases),
              'failures': sum(c.find('failure') is not None for c in cases), 'skipped': sum(c.find('skipped') is not None for c in cases)}
    accepted = proc.returncode == 0 and counts['passed'] == len(PRECHECK_CASES)
    tree = ast.parse((tt / 'precheck/precheck.py').read_text())
    inventory = next(n.value for n in ast.walk(tree) if isinstance(n, ast.Assign)
        and any(isinstance(k, ast.Name) and k.id == 'checks' for k in n.targets) and isinstance(n.value, ast.List))
    inapplicable = []
    for node in inventory.elts:
        keys = {k.value: v for k, v in zip(node.keys, node.values) if isinstance(k, ast.Constant)}
        if 'techs' in keys and TECH not in ast.literal_eval(keys['techs']):
            inapplicable.append(ast.literal_eval(keys['name']))
    write(out / 'result.json', {'status': 'passed' if accepted else 'failed', 'gds_sha256': sha(sources['gds']),
          'lef_sha256': sha(sources['lef']), 'netlist_sha256': sha(sources['netlist']),
          'xml_sha256': sha(results), 'checks': sorted(PRECHECK_CASES), 'other_technologies': inapplicable,
          'counts': counts, 'klayout': provenance})
    require(accepted, 'official precheck returned an error; see result.json and XML')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('check', choices=['gate', 'precheck'])
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--native-klayout', action='store_true',
                        help='Use isolated native macOS KLayout 0.30.8 from its verified publisher distribution')
    parser.add_argument('--native-gate', action='store_true',
                        help='Run fresh gate simulation with Icarus and cocotb installed on this host')
    parser.add_argument('--early', action='store_true', help='Use a completed producer-stage state before final export')
    parser.add_argument('--assets', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.native_gate and args.check != 'gate':
        parser.error('--native-gate requires the gate check')
    run, assets, out = (p.resolve() for p in (args.run, args.assets, args.output))
    if args.early:
        pattern = '*-openroad-fillinsertion' if args.check == 'gate' else '*-magic-writelef'
        stage, = (run / 'run').glob(pattern + '/state_out.json')
        state = read(stage)
        kinds = [('netlist', 'nl')] if args.check == 'gate' else [('netlist', 'nl'), ('gds', 'gds'), ('lef', 'lef')]
        views = {k: run / Path(state[tool]).relative_to('/out') for k, tool in kinds}
        out.mkdir(parents=True, exist_ok=False)
        lock = (out / 'running.lock').open('x')
        fcntl.flock(lock, fcntl.LOCK_EX)
        write(out / 'stage-sources.json', {'state': str(stage.relative_to(run)), 'state_sha256': sha(stage),
              'paths': {k: str(v.relative_to(run)) for k, v in views.items()},
              'sha256': {k: sha(v) for k, v in views.items()}})
    else:
        require(read(run / 'exit.json') == {'returncode': 0}, 'physical flow incomplete or failed')
        views = exports(run)
        out.mkdir(parents=True, exist_ok=False)
        early = run / (args.check + '-early')
        native_attempts = sorted(p for p in run.glob('precheck-native*') if p.is_dir())
        if args.check == 'precheck' and native_attempts:
            original_report = early / 'result.json'
            if not original_report.is_file() or read(original_report).get('status') != 'passed':
                early = native_attempts[-1]
        if not args.native_gate and (early / 'running.lock').is_file():
            with (early / 'running.lock').open() as lock:
                fcntl.flock(lock, fcntl.LOCK_SH)
        if (early / 'result.json').is_file() and not args.native_gate:
            source = read(early / 'stage-sources.json')
            result = read(early / 'result.json')
            require(result['status'] == 'passed' and all(sha(views[k]) == v for k, v in source['sha256'].items()),
                    'tested upstream views differ from final export')
            require(sha(run / source['state']) == source['state_sha256'], 'stage state changed')
            xml = early / ('test/results.xml' if args.check == 'gate' else 'tt/precheck/reports/results.xml')
            require(sha(xml) == result['xml_sha256'], 'tested XML changed')
            if args.check == 'gate':
                execute([sys.executable, ROOT / 'tools/check_rtl_test_results.py', xml, '--profile', 'flex-v3'], out / 'manifest-check.log')
            else:
                cases = list(ET.parse(xml).iter('testcase'))
                require(len(cases) == len(PRECHECK_CASES) and {c.get('name') for c in cases} == PRECHECK_CASES
                        and not any(list(c) for c in cases), 'early precheck inventory changed')
            result['bound_to_final_export'] = True
            result['execution_source'] = 'producer_stage'
            result['early_run'] = early.name
            result['final_views_sha256'] = source['sha256']
            write(out / 'result.json', result)
            return
    if args.check == 'gate':
        gate(out, assets, views, native=args.native_gate, final=not args.early)
    else:
        precheck(run, out, assets, views, native=args.native_klayout)


if __name__ == '__main__':
    main()
