#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Re-analyze the frozen routed block at 50 ns and 20 ns; never modify the layout."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

IMAGE = 'sha256:d109140b8f17fc54f4fca998beb8124f4949404ec52e339eebd2250854a18b5a'
SCRIPTS = '/nix/store/9k9an9gig3wy8psajmpm2c6pzl9qkiv1-python3-3.13.13-env/lib/python3.13/site-packages/librelane/scripts'
CORNERS = ['nom_fast_1p32V_m40C', 'nom_slow_1p08V_125C', 'nom_typ_1p20V_25C']


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--physical-run', type=Path, required=True, help='Retained runs/candidate directory')
    p.add_argument('--pdk', type=Path, required=True, help='Retained ihp-sg13cmos5l PDK root')
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    inp = out / 'input'
    inp.mkdir()
    physical = args.physical_run.resolve()
    config = json.loads((physical / 'resolved.json').read_text())
    manifest = {}

    def copy(source, dest):
        target = inp / dest
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        manifest[dest] = {'source': str(source), 'sha256': sha(target)}

    copy(Path(__file__).resolve(), 'run.py')
    copy(physical / 'resolved.json', 'resolved.json')
    copy(physical / '54-openroad-fillinsertion/tt_um_stephen_ebert_flex.nl.v', 'design.nl.v')
    copy(physical / '56-openroad-rcx/nom/tt_um_stephen_ebert_flex.nom.spef', 'design.nom.spef')
    libs = {}
    for corner in CORNERS:
        env = list((physical / '57-openroad-stapostpnr' / corner).glob('_env_*.tcl'))
        assert len(env) == 1
        copy(env[0], f'{corner}/original-env.tcl')
        for report in ['ws.max.rpt', 'ws.min.rpt', 'max.rpt', 'checks.rpt', 'violator_list.rpt']:
            copy(physical / '57-openroad-stapostpnr' / corner / report, f'{corner}/original-{report}')
        libs[corner] = []
        for lib in config['CELL_LIBS'][corner]:
            rel = lib.split('/assets/pdk/ihp-sg13cmos5l/')[1]
            copy(args.pdk.resolve() / rel, 'pdk/' + rel)
            libs[corner].append('/input/pdk/' + rel)
    save(out / 'input-manifest.json', manifest)
    save(out / 'plan.json', {
        'periods_ns': [50, 20], 'corners': CORNERS,
        'clock': 'clk', 'input_delay_ns': 10, 'output_delay_ns': 10,
        'uncertainty_ns': 0.25, 'load_pf': 0.006, 'derate_percent': 5,
        'nominal_extracted_rc_only': True,
        'baseline_acceptance': 'Replay setup and hold worst slack within 0.0001 ns of retained reports; no new coverage warnings.',
        'candidate_acceptance': 'All corners: nonnegative setup/hold slack, zero electrical violations, same annotation/constraint coverage.',
        'scope': 'Static re-analysis of existing routed block; not new place/routing or a frequency rating.',
    })
    docker = ['docker', 'run', '--rm', '--pull', 'never', '--network', 'none', '--cpus', '4',
              '--mount', f'type=bind,source={out},target=/work',
              '--mount', f'type=bind,source={inp},target=/input,readonly',
              '--workdir', '/work', '--entrypoint', 'python3', IMAGE]
    # Save exact runtime scripts and binary identity without installing anything.
    inspect = '''import hashlib,json,pathlib,shutil,subprocess
p=pathlib.Path("''' + SCRIPTS + '''")
d=pathlib.Path('/work/runtime'); d.mkdir()
records={}
for rel in ['base.sdc','openroad/sta/corner.tcl','openroad/common/io.tcl','openroad/common/set_global_connections.tcl']:
 b=(p/rel).read_bytes(); target=d/rel;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(b);records[rel]=hashlib.sha256(b).hexdigest()
sta=pathlib.Path(shutil.which('sta'));real=sta.resolve()
records['sta']={'path':str(sta),'real_path':str(real),'sha256':hashlib.sha256(real.read_bytes()).hexdigest(),'version':subprocess.check_output(['sta','-version'],text=True).strip()}
(d/'identity.json').write_text(json.dumps(records,indent=2)+'\\n')
'''
    r = subprocess.run(docker + ['-c', inspect], capture_output=True, text=True)
    (out / 'runtime-inspection.log').write_text(r.stdout + r.stderr)
    if r.returncode:
        raise RuntimeError('Runtime inspection failed; see retained log')

    results = []
    for period in [50, 20]:
        for corner in CORNERS:
            job = out / f'period-{period}' / corner
            job.mkdir(parents=True)
            relative = job.relative_to(out).as_posix()
            env = (inp / corner / 'original-env.tcl').read_text()
            # LibreLane expresses I/O delay as a clock-period percentage. Preserve
            # its absolute 10 ns budget when changing only the clock period.
            env += f'''\nset ::env(CLOCK_PERIOD) {period}
set ::env(IO_DELAY_CONSTRAINT) {1000 / period}
set ::env(CURRENT_NL) /input/design.nl.v
set ::env(_CURRENT_CORNER_NAME) {corner}
set ::env(_CURRENT_CORNER_LIBS) {{{' '.join(libs[corner])}}}
set ::env(_CURRENT_CORNER_NETLISTS) {{}}
set ::env(_CURRENT_SPEF_BY_CORNER) /input/design.nom.spef
set ::env(_SDC_IN) {SCRIPTS}/base.sdc
'''
            (job / 'env.tcl').write_text(env)
            (job / 'run.tcl').write_text(f'''set ::env(SCRIPTS_DIR) {SCRIPTS}
set ::env(_TCL_ENV_IN) /work/{relative}/env.tcl
source $::env(SCRIPTS_DIR)/openroad/sta/corner.tcl
puts "%OL_CREATE_REPORT explicit-register-paths.rpt"
report_checks -from [all_registers -clock_pins] -to [all_registers -data_pins] -path_delay max -group_path_count 3 -format full_clock_expanded -fields {{slew cap input net fanout}} -corner {corner}
puts "%OL_END_REPORT"
write_sdc -no_timestamp /work/{relative}/effective.sdc
puts "CLOCK_ENVELOPE_COMPLETE"
''')
            invoke = "import subprocess,sys;sys.exit(subprocess.call(['sta','-no_splash','-exit',sys.argv[1]]))"
            command = docker + ['-c', invoke, '/work/' + relative + '/run.tcl']
            save(job / 'command.json', command)
            start = time.monotonic()
            with (job / 'sta.log').open('w') as log:
                try:
                    proc = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=300)
                    code, timeout = proc.returncode, False
                except subprocess.TimeoutExpired:
                    code, timeout = None, True
            text = (job / 'sta.log').read_text()
            for name, body in re.findall(r'%OL_CREATE_REPORT (\S+)\n(.*?)%OL_END_REPORT', text, re.S):
                (job / name).write_text(body)
            metrics = {key: float(value) for key, value in re.findall(r'^%OL_METRIC_[FI] (\S+) (\S+)$', text, re.M)}
            warnings = [line for line in text.splitlines() if re.match(r'^(?:Error|Warning|\[ERROR|\[WARNING)', line)]
            result = {'period_ns': period, 'corner': corner, 'returncode': code, 'timeout': timeout,
                      'elapsed_seconds': round(time.monotonic() - start, 3), 'metrics': metrics,
                      'warnings': warnings, 'complete': 'CLOCK_ENVELOPE_COMPLETE' in text,
                      'log_sha256': sha(job / 'sta.log'), 'script_sha256': sha(job / 'run.tcl'),
                      'env_sha256': sha(job / 'env.tcl')}
            save(job / 'result.json', result)
            results.append(result)
            print(period, corner, 'returncode', code, 'complete', result['complete'], flush=True)
            if code != 0 or timeout or not result['complete'] or warnings:
                save(out / 'result.json', {'status': 'execution_failed', 'jobs': results})
                raise RuntimeError('STA did not complete cleanly; retained output for diagnosis')
    summary = {'status': 'executed', 'image': IMAGE, 'jobs': results,
               'input_manifest_sha256': sha(out / 'input-manifest.json'),
               'runtime_identity_sha256': sha(out / 'runtime/identity.json'),
               'limits': ['Existing layout only', 'Three PVT corners with nominal RC', 'No SDF simulation or silicon measurements', 'No rated Fmax derived']}
    save(out / 'result.json', summary)


if __name__ == '__main__':
    main()
