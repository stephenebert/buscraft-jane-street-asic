#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prepare a fresh current-source physical flow; run configuration preflight only.

This additive adapter keeps the old historical runners and their HEAD guards
unchanged. A separate, explicit launch is required to execute any CAD stage.
The source commit is recorded; the 9c9ca33 baseline remains historical lineage.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'experiments/identity_physical'))
from tools.reproduction_inputs import executable, require_checkout
from tools import check_build3 as build_guard
from tools import package_identity_supplement as packet
import run as screen


LAUNCHER = '''#!/usr/bin/env python3
# Generated preparation launcher: not executed by preparation.
import importlib.util,json,subprocess,sys
from datetime import datetime,timezone
from pathlib import Path
output=Path(__file__).resolve().parent
prepared=json.loads((output/'preparation.json').read_text())
root=Path(prepared['main'])
sys.path.insert(0,str(root/'experiments/identity_physical'))
import run as screen
screen.require(not(output/'process.json').exists() and not(output/'runs').exists(),'preserve existing attempt')
screen.require(screen.main_identity(root)==screen.read(output/'main-before.json'),'checkout changed; prepare a new directory')
for name,value in screen.read(output/'input-sha256.json').items():
 screen.require(screen.sha(output/'input'/name)==value,'prepared input changed: '+name)
for name,value in prepared['candidate_rtl_sha256'].items():
 screen.require(screen.sha(root/name)==value,'current RTL changed')
process=subprocess.run(prepared['flow_command'],text=True,capture_output=True)
screen.save(output/'process.json',dict(command=prepared['flow_command'],started_utc=datetime.now(timezone.utc).isoformat(),returncode=process.returncode,stdout=process.stdout,stderr=process.stderr))
screen.require(process.returncode==0,'launch failed; retained process receipt')
print(json.dumps(dict(status='launched',container_id=process.stdout.strip(),output=str(output))))
'''


def prepare(args):
    output = args.output.absolute()
    packet.require('..' not in output.parts, 'output must not contain parent traversal')
    packet.require(ROOT / 'build' in output.parents, 'use a new output under this checkout build/')
    require_checkout(ROOT, 'Full physical replay preparation')
    # This checks the integrated source against the separately pinned physical
    # manifest. It intentionally does not assert a historical current HEAD.
    binding = build_guard.verify(ROOT)
    manifest_path = ROOT / 'results/buscraft_identity_evidence_manifest.json'
    evidence = args.evidence.resolve()
    restored = packet.verify_restored(evidence, manifest_path)
    source_input = evidence / 'candidate' / packet.FULL / 'input'
    packet.require(packet.sha(source_input / 'config.json') == screen.CONFIG_HASH and
                   packet.sha(source_input / 'reference-resolved.json') == screen.RESOLVED_HASH,
                   'restored accepted configuration differs')
    assets = args.assets.resolve()
    pdk, tt = assets / 'build/physical-closure-tools/pdk', assets / 'build/tt-support-tools'
    packet.require(screen.capture(['git', 'rev-parse', 'HEAD'], tt) == screen.TT and
                   not screen.capture(['git', 'status', '--porcelain'], tt), 'cached TT source differs')
    packet.require((pdk / 'ihp-sg13cmos5l/SOURCES').read_text().strip() == 'IHP-Open-PDK ' + screen.PDK,
                   'cached PDK differs')
    docker = [str(executable(args.docker)), '--host', 'unix://' + str(args.socket.resolve())]
    image = json.loads(screen.capture(docker + ['image', 'inspect', screen.IMAGE]))[0]
    packet.require(image['Id'] == screen.IMAGE and image['Architecture'] == 'arm64', 'runtime image differs')
    output = packet.new_directory(output)
    inputs = output / 'input'; shutil.copytree(source_input, inputs)
    # Copy byte-identical currently qualified RTL rather than relying on a
    # historical filename or allowing arbitrary new RTL to inherit qualification.
    for name, value in packet.RTL.items():
        target = inputs / Path(name).name
        target.chmod(0o644); shutil.copyfile(ROOT / name, target)
        packet.require(packet.sha(target) == value, 'source changed while copying')
    for path in inputs.iterdir():
        packet.require(path.is_file() and not path.is_symlink(), 'unexpected input entry')
        path.chmod(0o444)
    screen.save(output / 'input-sha256.json', {p.name: packet.sha(p) for p in inputs.iterdir()})
    screen.save(output / 'main-before.json', screen.main_identity(ROOT))
    screen.save(output / 'image-inspect.json', image)
    screen.save(output / 'current-build-binding.json', binding)
    screen.save(output / 'restored-evidence-check.json', restored)
    common = docker + ['run', '--pull', 'never', '--network', 'none', '--cpus', '4',
        '--mount', 'type=bind,source=%s,target=/assets/pdk,readonly' % pdk,
        '--mount', 'type=bind,source=%s,target=/assets/tt,readonly' % tt,
        '--mount', 'type=bind,source=%s,target=/output' % output,
        '--mount', 'type=bind,source=%s,target=/input,readonly' % inputs,
        '--mount', 'type=bind,source=%s,target=/output/input,readonly' % inputs,
        '--workdir', '/output', '--entrypoint', 'python3']
    preflight = common + ['--rm', screen.IMAGE, '/input/full.py', '--container-preflight']
    with (output / 'preflight.log').open('x') as log:
        process = subprocess.run(preflight, stdout=log, stderr=subprocess.STDOUT)
    screen.save(output / 'preflight-execution.json', {'argv': preflight, 'returncode': process.returncode})
    packet.require(process.returncode == 0, 'configuration preflight failed; preserve output and inspect log')
    result = screen.read(output / 'preflight.json')
    packet.require(result['status'] == 'passed' and result['physical_steps_executed'] is False and
                   len(result['steps']) == 80 and not (output / 'runs').exists(), 'preflight scope differs')
    for name, value in packet.RTL.items():
        packet.require(result['resolved_file_sha256']['/input/' + Path(name).name] == value,
                       'preflight RTL differs')
    name = 'buscraft-identity-' + hashlib.sha256(str(output).encode()).hexdigest()[:12]
    command = common + ['--detach', '--name', name, screen.IMAGE, '-m', 'librelane', '--manual-pdk',
        '--pdk-root', '/assets/pdk', '--pdk', 'ihp-sg13cmos5l', '--design-dir', '/output',
        '--run-tag', 'candidate', '--jobs', '4', '--condensed', '/input/config.json']
    prepared = dict(schema='buscraft-identity-full-preparation-v1', status='prepared_and_preflight_passed',
        prepared_utc=datetime.now(timezone.utc).isoformat(), baseline_commit=screen.BASELINE,
        source_commit=screen.capture(['git', 'rev-parse', 'HEAD'], ROOT), candidate_rtl_sha256=packet.RTL,
        preparation_adapter='current-qualified-source-v1', preparation_adapter_sha256=packet.sha(Path(__file__)),
        current_build_binding_sha256=packet.sha(output / 'current-build-binding.json'),
        restored_evidence_manifest_sha256=packet.sha(manifest_path), image=screen.IMAGE,
        docker=docker, flow_command=command, preflight_command=preflight,
        fresh_synthesis=True, initial_state_imported=False, config_sha256=screen.CONFIG_HASH,
        main=str(ROOT), assets=str(assets), network='none', optimization_profile='setup-margin-2ns',
        absolute_io_budgets_ns=10, clock_period_ns=25, step_count=80,
        physical_steps_executed=False)
    screen.save(output / 'preparation.json', prepared)
    (output / 'launch-prepared.py').write_text(LAUNCHER)
    screen.save(output / 'next-commands.json', {
        'launch_requires_explicit_execution': [sys.executable, '-B', str(output / 'launch-prepared.py')],
        'collect_after_exit': [sys.executable, '-B', str(ROOT / 'experiments/identity_physical/full.py'),
                              'collect', '--output', str(output)],
        'audit_after_success': [sys.executable, '-B', str(ROOT / 'experiments/identity_physical/full_audit.py'),
                               '--physical', str(output), '--output', str(output.parent / (output.name + '-audit'))],
        'qualification': 'After successful flow/independent audit, run separate official precheck and functional gate qualification; flow exit alone is not acceptance.'})
    return dict(status='prepared_and_preflight_passed', output=str(output),
        source_commit=prepared['source_commit'], candidate_rtl_sha256=packet.RTL,
        config_sha256=screen.CONFIG_HASH, resolved_config_sha256=packet.sha(output / 'preflight-resolved.json'),
        preparation_sha256=packet.sha(output / 'preparation.json'),
        current_build_binding_sha256=prepared['current_build_binding_sha256'],
        physical_steps_executed=False, scope='Pinned offline configuration-only preflight; full-flow command emitted, not launched.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', type=Path, required=True, help='Complete restored identity evidence packet')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--assets', type=Path, default=ROOT.parent / 'protocol-emulator-asic')
    parser.add_argument('--docker', type=Path, default=Path('docker'))
    parser.add_argument('--socket', type=Path, default=Path.home() / '.docker/run/docker.sock')
    print(json.dumps(prepare(parser.parse_args()), indent=2, sort_keys=True))
