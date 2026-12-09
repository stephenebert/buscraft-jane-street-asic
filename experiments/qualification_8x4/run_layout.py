#!/usr/bin/env python3
"""Build the reviewed Buscraft source with the November 2026 Tiny Tapeout 8x4 floorplan."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
PINS = {
    'template': '4b1204ab387b5ab94db1d57067051d8d89a2f83c',
    'action': 'e7a50f8f46f9f8df4b2c9935bfeb1cbc6b6ae4f6',
    'tt': '0922544e6c7f6126047c3fba720b0437fa32a1b8',
}
IMAGE = 'ghcr.io/librelane/librelane@sha256:af2405f5d48d8fe14d406ecce913811177a95e365e3b625859677307cace2469'
PDK = '89d42ee6d2fd9b50b86a1aada6fee6673c3e6008'
TOP = 'tt_um_stephen_ebert_flex'
TECH = 'ihp-sg13cmos5l'
RESIZER_SCRIPT = ('/nix/store/ph0vnhcddcpk51pcycqqyz5qc2jgp3r3-python3.13-librelane-3.1.0.dev4'
                  '/lib/python3.13/site-packages/librelane/scripts/openroad/rsz_timing_postgrt.tcl')
RESIZER_SHA = '17a7b1f4a7bce58cd2e33f6b7fc4a9a822a3332cee8901216184897e437ddec3'


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def output(*command):
    return subprocess.check_output(command, text=True).strip()


def write(path, data):
    with path.open('x') as stream:
        json.dump(data, stream, indent=2, sort_keys=True)
        stream.write('\n')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assets', required=True, type=Path,
                        help='Parent of upstream/{template,action,tt} and official-pdk')
    parser.add_argument('--output', required=True, type=Path, help='New output directory')
    parser.add_argument('--tt-python', required=True, type=Path)
    parser.add_argument('--edge-shift', action='store_true',
                        help='Materialize and verify the separate experimental core')
    parser.add_argument('--identified-edge', action='store_true',
                        help='Use the complete build-4 source export already exercised by the uploader')
    parser.add_argument('--area-0', action='store_true',
                        help='Select the earlier qualified synthesis strategy in the isolated copy')
    parser.add_argument('--fanout-eco', action='store_true',
                        help='Split one routed baseline fanout using one standard buffer')
    parser.add_argument('--sensor-output-eco', action='store_true',
                        help='Apply the build-4 sensor output path repair before detailed routing')
    parser.add_argument('--historical-baseline', action='store_true',
                        help='Rebuild the original unmodified 8x4 comparison using build-3 logic')
    parser.add_argument('--cpu-limit', choices=(2, 4), type=int, default=4,
                        help='Docker CPU quota; the physical tool always uses four worker threads')
    args = parser.parse_args()
    stock_build = not any((args.edge_shift, args.identified_edge, args.area_0, args.fanout_eco,
                           args.sensor_output_eco, args.historical_baseline))
    if stock_build:
        args.identified_edge = args.area_0 = True
    require(not args.historical_baseline or not (args.edge_shift or args.identified_edge or args.sensor_output_eco),
            '--historical-baseline cannot select the edge instruction')
    require(not args.identified_edge or (args.area_0 and not args.edge_shift),
            '--identified-edge requires --area-0 and selects its own sources')
    require(not args.fanout_eco or (args.area_0 and not args.edge_shift and not args.identified_edge),
            'ECO applies to the AREA 0 baseline')
    require(not args.sensor_output_eco or args.identified_edge,
            '--sensor-output-eco requires --identified-edge and --area-0')
    source_root = ROOT if args.identified_edge else ROOT / 'hardware/build3'
    assets, target = args.assets.resolve(), args.output.resolve()
    runtime = args.tt_python.absolute()
    for name, revision in PINS.items():
        checkout = assets / 'upstream' / name
        require(output('git', '-C', str(checkout), 'rev-parse', 'HEAD') == revision, name + ' revision')
        require(not output('git', '-C', str(checkout), 'status', '--porcelain', '--untracked-files=no'), name + ' changed')
    pdk = assets / 'official-pdk'
    require((pdk / TECH / 'SOURCES').read_text().split() == ['IHP-Open-PDK', PDK], 'Ciel PDK revision')
    image = json.loads(output('docker', 'image', 'inspect', IMAGE))[0]
    require(image['Architecture'] == 'arm64' and IMAGE in image['RepoDigests'], 'runtime identity')
    require(not target.exists(), 'use a fresh output directory to preserve attempts')
    project = target / 'project'
    src = project / 'src'
    target.mkdir(parents=True)
    with (target / 'baseline-check.json').open('x') as log:
        subprocess.run([sys.executable, str(ROOT / 'tools/check_buscraft_build.py')], check=True, stdout=log)
    if args.identified_edge:
        prepare = [sys.executable, '-B', ROOT / 'tools/prepare_edge_hardware.py', project]
        if not stock_build:
            prepare.append('--historical')
        subprocess.run(prepare, check=True)
        upload = json.loads((ROOT / 'experiments/prepared_bit/identified-upload.json').read_text())['prepared']
        exported = json.loads((project / 'source-receipt.json').read_text())
        require(exported['hardware_identity'] == upload['identity'] and upload['identity']['build_profile'] == 4,
                'export differs from the tested build-4 hardware identity')
        require({v.name: sha(v) for v in src.glob('*.v')} == upload['rtl_sha256'],
                'RTL differs from the build-4 public-pin test')
        require(all(sha(project / name) == digest for name, digest in exported['source_sha256'].items()),
                'source export differs from its manifest')
    else:
        src.mkdir(parents=True)
        (project / 'docs').mkdir()
        info = json.loads((source_root / 'info.yaml').read_text())
        require(info['project']['tiles'] == '6x4' and info['project']['top_module'] == TOP, 'baseline metadata')
        info['project']['tiles'] = '8x4'
        write(project / 'info.yaml', info)
        shutil.copyfile(source_root / 'docs/info.md', project / 'docs/info.md')
        for name in [*info['project']['source_files'], 'config.json']:
            shutil.copyfile(source_root / 'src' / name, src / name)
    if args.area_0 and not args.identified_edge:
        source_config = json.loads((src / 'config.json').read_text())
        require('SYNTH_STRATEGY' not in source_config, 'refuse to replace an explicit production synthesis strategy')
        source_config['SYNTH_STRATEGY'] = 'AREA 0'
        (src / 'config.json').write_text(json.dumps(source_config, indent=2, sort_keys=True) + '\n')
    if args.edge_shift:
        candidate = ROOT / 'experiments/prepared_bit/candidate.py'
        subprocess.run([sys.executable, str(candidate), str(src / 'flex_core.v')], check=True)
        require(sha(src / 'flex_core.v') == '96dc23c7b820e167226baeadf480ddf430d054e8e45cb51a4752117d6703d9e9',
                'candidate differs from experimental identity')
    tt = assets / 'upstream/tt'
    shutil.copytree(tt, project / 'tt', ignore=shutil.ignore_patterns('.git', '__pycache__'))
    env = dict(os.environ, PATH=str(runtime.parent) + os.pathsep + os.environ['PATH'], PYTHONDONTWRITEBYTECODE='1')
    cmd = [str(runtime), 'tt/tt_tool.py', '--create-user-config', '--pdk', TECH]
    with (target / 'official-generator.log').open('x') as log:
        subprocess.run(cmd, env=env, cwd=project, stdout=log, stderr=subprocess.STDOUT, check=True)
    generated = json.loads((src / 'config_merged.json').read_text())
    template = project / 'tt/tech' / TECH / 'def/tt_block_8x4_pgvdd.def'
    require(generated['DIE_AREA'] == '0 0 1724.16 710.64'
            and 'DIEAREA ( 0 0 ) ( 1724160 710640 )' in template.read_text(), '8x4 geometry')
    require(generated['FP_DEF_TEMPLATE'] == 'dir::../tt/tech/' + TECH + '/def/' + template.name,
            'wrong template')
    for key, value in json.loads((src / 'config.json').read_text()).items():
        if key != '//':
            require(generated[key] == value, 'production setting differs: ' + key)
    require(generated.get('SYNTH_STRATEGY') == ('AREA 0' if args.area_0 else None), 'synthesis profile differs')
    cmd = ['docker', 'run', '--pull', 'never', '--network', 'none', '--cpus', str(args.cpu_limit),
           '--mount', f'type=bind,source={project},target=/project,readonly',
           '--mount', f'type=bind,source={target},target=/out',
           '--mount', f'type=bind,source={pdk},target=/pdk,readonly',
           '--workdir', '/project', '--entrypoint', 'python3', IMAGE,
           '-m', 'librelane', '--manual-pdk', '--pdk-root', '/pdk', '--pdk', TECH,
           '--jobs', '4', '--condensed', '--run-tag', 'buscraft8x4', '--force-run-dir', '/out/run',
           '/project/src/config_merged.json']
    inputs = [project / 'info.yaml', *sorted(src.glob('*.v')), *sorted(src.glob('*.sdc')), src / 'config.json',
              src / 'config_merged.json', template]
    if args.identified_edge:
        inputs.extend([project / 'docs/info.md', project / 'source-receipt.json'])
    eco = None
    if args.fanout_eco or args.sensor_output_eco:
        source = project / ('sensor_output_eco.tcl' if args.sensor_output_eco else 'fanout_eco.tcl')
        override = project / 'rsz_timing_postgrt.tcl'
        shutil.copyfile(Path(__file__).with_name(source.name), source)
        original = subprocess.check_output(['docker', 'run', '--rm', '--network', 'none',
                                            '--entrypoint', 'cat', IMAGE, RESIZER_SCRIPT])
        require(hashlib.sha256(original).hexdigest() == RESIZER_SHA, 'upstream resizer script differs')
        marker = b'# Re-DPL and GRT\n'
        require(original.count(marker) == 1, 'expected one final placement and routing point')
        override.write_bytes(original.replace(marker, f'source /project/{source.name}\n\n'.encode() + marker))
        where = cmd.index('--workdir')
        cmd[where:where] = ['--mount', f'type=bind,source={override},target={RESIZER_SCRIPT},readonly']
        inputs.extend([source, override])
        eco = {'upstream_resizer_script_sha256': RESIZER_SHA, 'container_script': RESIZER_SCRIPT,
               'source': source.name, 'override': 'rsz_timing_postgrt.tcl'}
    write(target / 'preparation.json', {'source_head': output('git', '-C', str(ROOT), 'rev-parse', 'HEAD'),
          'variant': 'identified-edge' if args.identified_edge else ('edge-shift' if args.edge_shift else 'unchanged'),
          'synthesis_profile': 'AREA 0' if args.area_0 else 'dev4-default',
          'fanout_eco': eco if args.fanout_eco else None,
          **({'sensor_output_eco': eco} if args.sensor_output_eco else {}),
          'upstream': PINS, 'runtime': IMAGE, 'image_id': image['Id'], 'pdk': PDK,
          'generator_command': ['tt/tt_tool.py', '--create-user-config', '--pdk', TECH],
          'flow_command': cmd, 'geometry_um': [1724.16, 710.64],
          'inputs_sha256': {str(path.relative_to(project)): sha(path) for path in inputs}})
    (target / 'run').mkdir()
    with (target / 'flow.log').open('x') as log:
        process = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT)
    write(target / 'exit.json', {'returncode': process.returncode})
    return process.returncode


if __name__ == '__main__':
    sys.exit(main())
