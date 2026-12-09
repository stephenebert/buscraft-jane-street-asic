#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run only 30 ns and 25 ns STA against the frozen clock-envelope inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SCRIPTS = '/nix/store/9k9an9gig3wy8psajmpm2c6pzl9qkiv1-python3-3.13.13-env/lib/python3.13/site-packages/librelane/scripts'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    plan = json.loads((HERE / 'plan.json').read_text())
    assert sha(HERE / 'plan.json') == (HERE / 'plan.sha256').read_text().strip()
    reference = json.loads((ROOT / 'results/clock_envelope.json').read_text())
    assert reference['evidence']['sha256'] == plan['reference_archive_sha256']
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    sources = {}
    for file in [ROOT/'LICENSE', ROOT/'NOTICE', ROOT/'results/clock_envelope.json',
                 ROOT/'experiments/clock_envelope/restore.py', *sorted(HERE.glob('*'))]:
        if not file.is_file():
            continue
        name = file.relative_to(ROOT).as_posix()
        target = out / 'source' / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file, target)
        sources[name] = sha(target)
    save(out / 'source-manifest.json', sources)
    restore = [sys.executable, '-B', str(ROOT/'experiments/clock_envelope/restore.py'),
               '--output', str(out/'reference-restoration')]
    save(out/'reference-restore-command.json', restore)
    r = subprocess.run(restore, capture_output=True, text=True)
    (out/'reference-restore.log').write_text(r.stdout + r.stderr)
    assert r.returncode == 0, 'Original reference archive did not verify'
    ref = out/'reference-restoration/evidence'
    inp = ref/'input'
    docker = ['docker', 'run', '--rm', '--pull', 'never', '--network', 'none', '--cpus', '4',
              '--mount', f'type=bind,source={out},target=/work',
              '--mount', f'type=bind,source={inp},target=/input,readonly',
              '--workdir', '/work', '--entrypoint', 'python3', plan['image']]
    inspect = '''import hashlib,json,pathlib,shutil,subprocess
p=pathlib.Path("''' + SCRIPTS + '''")
records={}
for rel in ['base.sdc','openroad/sta/corner.tcl','openroad/common/io.tcl','openroad/common/set_global_connections.tcl']:
 records[rel]=hashlib.sha256((p/rel).read_bytes()).hexdigest()
sta=pathlib.Path(shutil.which('sta'));real=sta.resolve()
records['sta']={'path':str(sta),'real_path':str(real),'sha256':hashlib.sha256(real.read_bytes()).hexdigest(),'version':subprocess.check_output(['sta','-version'],text=True).strip()}
print(json.dumps(records,sort_keys=True))
'''
    r = subprocess.run(docker + ['-c', inspect], capture_output=True, text=True)
    (out/'runtime-inspection.log').write_text(r.stdout + r.stderr)
    assert r.returncode == 0
    runtime = json.loads(r.stdout)
    assert runtime == json.loads((ref/'runtime/identity.json').read_text()), 'Runtime changed'
    save(out/'runtime.json', runtime)
    jobs = []
    for period in plan['periods_ns']:
        for corner in plan['corners']:
            previous = ref/'period-50'/corner
            job = out/f'period-{period}'/corner
            job.mkdir(parents=True)
            relative = job.relative_to(out).as_posix()
            original = (previous/'env.tcl').read_text()
            needle = '\nset ::env(CLOCK_PERIOD) 50\nset ::env(IO_DELAY_CONSTRAINT) 20.0\n'
            assert original.count(needle) == 1
            env = original.replace(needle, f'\nset ::env(CLOCK_PERIOD) {period}\nset ::env(IO_DELAY_CONSTRAINT) {1000 / period}\n')
            (job/'env.tcl').write_text(env)
            script = (previous/'run.tcl').read_text().replace('/work/period-50/', f'/work/period-{period}/')
            (job/'run.tcl').write_text(script)
            invoke = "import subprocess,sys;sys.exit(subprocess.call(['sta','-no_splash','-exit',sys.argv[1]]))"
            command = docker + ['-c', invoke, '/work/' + relative + '/run.tcl']
            save(job/'command.json', command)
            begin = time.monotonic()
            with (job/'sta.log').open('w') as log:
                try:
                    proc = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=300)
                    code, timeout = proc.returncode, False
                except subprocess.TimeoutExpired:
                    code, timeout = None, True
            text = (job/'sta.log').read_text()
            for name, body in re.findall(r'%OL_CREATE_REPORT (\S+)\n(.*?)%OL_END_REPORT', text, re.S):
                (job/name).write_text(body)
            metrics = {key: float(value) for key, value in re.findall(r'^%OL_METRIC_[FI] (\S+) (\S+)$', text, re.M)}
            warnings = [line for line in text.splitlines() if re.match(r'^(?:Error|Warning|\[ERROR|\[WARNING)', line)]
            result = {'period_ns': period, 'corner': corner, 'returncode': code, 'timeout': timeout,
                      'elapsed_seconds': round(time.monotonic()-begin, 3), 'metrics': metrics,
                      'warnings': warnings, 'complete': 'CLOCK_ENVELOPE_COMPLETE' in text,
                      'log_sha256': sha(job/'sta.log'), 'script_sha256': sha(job/'run.tcl'),
                      'env_sha256': sha(job/'env.tcl')}
            save(job/'result.json', result)
            jobs.append(result)
            save(out/'result.json', {'status': 'in_progress', 'jobs': jobs})
            print(period, corner, 'returncode', code, 'complete', result['complete'], flush=True)
    complete = all(j['returncode'] == 0 and not j['timeout'] and j['complete'] and not j['warnings'] for j in jobs)
    save(out/'result.json', {'schema': 'clock-margin-run-v1', 'status': 'executed' if complete else 'execution_failed',
                           'jobs': jobs, 'plan_sha256': sha(HERE/'plan.json'),
                           'source_manifest_sha256': sha(out/'source-manifest.json'),
                           'runtime_sha256': sha(out/'runtime.json'),
                           'reference_archive_sha256': plan['reference_archive_sha256']})
    if not complete:
        raise SystemExit('At least one job did not execute cleanly; all outputs retained')


if __name__ == '__main__':
    main()
