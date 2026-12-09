#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run matched recovery applications on the candidate at 20 and 40 MHz.

Derive isolated copies of the established Linux fixture. Historical sources and
evidence stay untouched. Every changed source is recorded before execution.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.application_recovery_paths import run as original

CORE = 'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'
FROZEN_CORE = '8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4'
APP = 'experiments/application_recovery_paths/'
CASE_IDS = ('healthy', 'lost-address', 'lost-first-data', 'lost-final-data', 'stale-payload-control')
BASE_PLAN_SHA256 = 'bffff10f5c2f3ff3890c63f09891ce7619939bc4f13b2a4906dc8e9e14884730'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n')


def replace_once(text, old, new):
    require(text.count(old) == 1, 'fixture adaptation anchor changed: ' + old)
    return text.replace(old, new, 1)


def derive(destination, clock_hz):
    require(type(clock_hz) is int and clock_hz in (20_000_000, 40_000_000), 'unsupported clock')
    require(not destination.exists(), 'preserve existing derived source')
    require(sha(ROOT/'src/flex_core.v') in (FROZEN_CORE, CORE), 'unqualified production core')
    require(sha(ROOT/'experiments/flexibility/rtl/flex_core.v') == FROZEN_CORE,
            'retained frozen core changed')
    core = ROOT/'experiments/hardware_extension/rtl/flex_core.v'
    require(sha(core) == CORE, 'candidate core changed')
    sources = original.sources()
    sources['experiments/hardware_extension/rtl/flex_core.v'] = CORE
    for path in Path(__file__).parent.glob('*'):
        if path.is_file():
            sources[str(path.relative_to(ROOT))] = sha(path)
    for name, digest in sources.items():
        target = destination/name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT/name, target)
        require(sha(target) == digest, 'source changed while copying: ' + name)
    changes = []

    def change(name, text):
        target = destination/name
        before = sha(target)
        target.write_text(text)
        changes.append(dict(path=name, original_sha256=before, derived_sha256=sha(target)))

    # This replacement occurs only in the isolated fixture tree, never src/.
    change('src/flex_core.v', core.read_text())
    period = 1_000_000_000_000 // clock_hz
    plan = json.loads((destination/APP/'plan.json').read_text())
    plan.update(clock_hz=clock_hz, clock_profile=('supported-20mhz-v1' if clock_hz == 20_000_000
                                                else 'experimental-40mhz-v1'),
                candidate_core_sha256=CORE)
    plan['limits'] = [s.replace('20MHz simulated chiptime', str(clock_hz//1_000_000)+'MHz simulated chiptime')
                      .replace('Unchanged flex-v3 RTL and baseline;', 'Experimental candidate RTL; frozen baseline preserved;')
                      for s in plan['limits']]
    change(APP+'plan.json', json.dumps(plan, indent=2)+'\n')

    tb = (destination/APP/'tb.v').read_text()
    tb = replace_once(tb, 'always #25000 clk=~clk;', 'always #%d clk=~clk;' % (period//2))
    # Observe the actual fixture clock independently of declared frequency.
    counter = '''
 reg [63:0] clock_edges=0, clock_first_ps=0, clock_last_ps=0;
 reg [63:0] clock_min_ps=64'hffffffffffffffff, clock_max_ps=0;
 reg [63:0] clock_delta_ps=0;
 always @(posedge clk) begin
  if(clock_edges==0) clock_first_ps=$time;
  else begin
   clock_delta_ps=$time-clock_last_ps;
   if(clock_delta_ps<clock_min_ps) clock_min_ps=clock_delta_ps;
   if(clock_delta_ps>clock_max_ps) clock_max_ps=clock_delta_ps;
  end
  clock_last_ps=$time; clock_edges=clock_edges+1;
 end
'''
    tb = replace_once(tb, 'endmodule', counter+'endmodule')
    change(APP+'tb.v', tb)
    bench = (destination/APP/'bench.py').read_text()
    require(bench.count('firmware()') == 2, 'firmware call inventory changed')
    bench = bench.replace('firmware()', 'firmware(clock_hz=%d)' % clock_hz)
    bench = replace_once(bench, '            program=firmware(', '''            clock_observation={name:int(getattr(self.d,name).value) for name in
                ('clock_edges','clock_first_ps','clock_last_ps','clock_min_ps','clock_max_ps')},
            program=firmware(''')
    change(APP+'bench.py', bench)
    verifier = (destination/APP/'verify.py').read_text()
    verifier = replace_once(verifier, "PLAN_SHA256 = 'bffff10f5c2f3ff3890c63f09891ce7619939bc4f13b2a4906dc8e9e14884730'",
                            "PLAN_SHA256 = '%s'" % sha(destination/APP/'plan.json'))
    verifier = replace_once(verifier, FROZEN_CORE, CORE)
    change(APP+'verify.py', verifier)
    record = dict(schema='buscraft-recovery-clock-derivation-v1', clock_hz=clock_hz,
                  period_ps=period, candidate_core_sha256=CORE, original_sources=sources,
                  changes=changes, derived_sources={n:sha(destination/n) for n in sources},
                  note='Only isolated execution copies are adapted. Actual observation checks and outcomes are retained.')
    save(destination/'derivation.json', record)
    return record


def clock_check(observation, clock_hz):
    require(type(clock_hz) is int and clock_hz in (20_000_000, 40_000_000), 'unsupported clock')
    period = 1_000_000_000_000 // clock_hz
    value = observation['clock_observation']
    require(all(type(value.get(n)) is int for n in ('clock_edges','clock_first_ps','clock_last_ps','clock_min_ps','clock_max_ps')),
            'invalid observed clock fields')
    require(value['clock_edges'] > 100 and value['clock_min_ps'] == value['clock_max_ps'] == period,
            'actual clock cadence differs')
    require(value['clock_last_ps']-value['clock_first_ps'] == (value['clock_edges']-1)*period,
            'missing observed clock interval')
    first = observation['startup_rows'][0]['t_ps']
    end = observation['zero_absolute_ps']+observation['end_ps']
    require(0 <= value['clock_first_ps'] <= first+period and
            end-period <= value['clock_last_ps'] <= end,
            'clock observation does not span the complete application capture')
    require(observation['program']['clock_hz'] == clock_hz, 'program clock declaration differs')
    words = observation['program']['engines'][1]['words']
    expected_limit = 0xE000 | (1250 * (clock_hz//20_000_000))
    require([w for w in words if w >> 12 == 14] == [expected_limit], 'operation deadline was not preserved')
    return value


def observe(directory, clock_hz):
    """Add frequency and capture coverage checks to the unchanged app audit."""
    audited = json.loads((directory/'audit.json').read_text())
    require(audited['status'] == 'passed' and audited['positive_boots'] == 4 and
            audited['negative_control_boots'] == 1 and audited['boot_archives_checked'] == 5,
            'full application/binary audit did not pass')
    require(isinstance(audited.get('cases'), list) and
            [case.get('id') for case in audited['cases']] == list(CASE_IDS),
            'application case inventory differs')
    require(sha(directory/'run/freeze.json') == audited['freeze_sha256'] and
            sha(directory/'run/execution.json') == audited['execution_sha256'],
            'application audit is not bound to the execution receipts')
    freeze = json.loads((directory/'run/freeze.json').read_text())
    for name in (APP+'audit.py', 'experiments/stalled_host/audit.py'):
        require(sha(ROOT/name) == freeze['source_manifest'][name], 'independent observer source differs')
    from experiments.application_recovery_paths.audit import audit as wire_audit
    require(sha(ROOT/APP/'plan.json') == BASE_PLAN_SHA256, 'original application contract changed')
    specs = json.loads((ROOT/APP/'plan.json').read_text())['cases']
    require([spec['id'] for spec in specs] == list(CASE_IDS), 'original application case inventory differs')
    cases = []
    for case, spec in zip(audited['cases'], specs):
        negative = case['id'] == 'stale-payload-control'
        require(case.get('accepted') is True and
                case.get('audit_status') == ('failed' if negative else 'passed') and
                case.get('audit_failures') == (['retry payload is not fresh'] if negative else []),
                'application case outcome differs')
        expected_files = {case['id']+'/'+name for name in
                          ('wire/observations.json','wire/isolated.json','console.log',
                           'audit.json','controls.json','execution.json')}
        require(set(case['files']) == expected_files, 'application evidence inventory differs')
        for name, digest in case['files'].items():
            path = (directory/'run'/name).resolve()
            require(path.is_relative_to((directory/'run'/case['id']).resolve()),
                    'application audit file escapes its case')
            require(sha(path) == digest, 'application audit file changed: '+name)
        folder = directory/'run'/case['id']/'wire'
        independent = wire_audit(folder/'observations.json', folder/'isolated.json',
                                 folder.parent/'console.log', spec)
        require(independent['status'] == case['audit_status'] and
                independent['failures'] == case['audit_failures'] and
                independent.get('guest_results') == case['guest_results'] and
                independent.get('uart') == case['uart'],
                'fresh public-wire application audit differs')
        checks = {}
        for filename in ('observations.json', 'isolated.json'):
            obs = json.loads((folder/filename).read_text())
            checks[filename] = clock_check(obs, clock_hz)
        cases.append(dict(id=case['id'], clock_observations=checks,
                          guest_results=case['guest_results'], application_accepted=case['accepted'],
                          audit_status=case['audit_status'], audit_failures=case['audit_failures'],
                          uart=case['uart'], same_descriptor=case['same_descriptor']))
    return dict(status='passed', clock_hz=clock_hz, cases=cases,
                application_audit_sha256=sha(directory/'audit.json'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dependency-build', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    require(not out.exists() and (ROOT/'build').resolve() in out.parents, 'use a fresh build directory')
    out.mkdir(parents=True)
    results = []
    try:
        # Derive both source trees before the first execution.
        roots = [(hz, out/str(hz)/'source') for hz in (20_000_000, 40_000_000)]
        for hz, source in roots:
            derive(source, hz)
        for hz, source in roots:
            execution = source/'build/execution'
            command = [sys.executable, '-I', '-B', str(source/APP/'reproduce.py'),
                       '--dependency-build', str(args.dependency_build.resolve()), '--output', str(execution)]
            with (source.parent/'execution.log').open('x') as log:
                result = subprocess.run(command, cwd=source, stdout=log, stderr=subprocess.STDOUT,
                                        env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
            save(source.parent/'command.json', dict(command=command, returncode=result.returncode))
            require(result.returncode == 0, 'application execution failed: '+str(hz))
            checked = observe(execution, hz)
            derivation = json.loads((source/'derivation.json').read_text())
            for name, digest in derivation['derived_sources'].items():
                require(sha(source/name) == digest, 'derived execution source changed: '+name)
            checked.update(derivation_sha256=sha(source/'derivation.json'),
                           execution=str(execution.relative_to(out)))
            results.append(checked)
            save(out/'progress.json', results)
        require([x['clock_hz'] for x in results] == [20_000_000, 40_000_000], 'incomplete clock matrix')
        report = dict(status='passed', clocks=results, limits=[
            'Actual Linux I2C core, i2c-dev and application in QEMU with functional candidate RTL.',
            'Cached qualified local runtime/kernel; small fixture and guests rebuilt. No new dependency build.',
            'Virtual chip time does not advance during guest or IPC waits; no wall-clock latency claim.',
            'No SDF, physical board or silicon measurement. Frozen production RTL and prior evidence unchanged.'])
    except Exception as error:
        report = dict(status='failed', clocks=results, error=repr(error))
        raise
    finally:
        save(out/'report.json', report)
    print(json.dumps(dict(status=report['status'], clocks=len(results))), flush=True)


if __name__ == '__main__':
    main()
