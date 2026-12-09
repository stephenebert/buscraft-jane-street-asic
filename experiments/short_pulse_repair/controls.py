# SPDX-License-Identifier: Apache-2.0
"""Compile exact baseline/candidate handler excerpts and test snapshot semantics."""
import hashlib
import itertools
import json
from pathlib import Path
import re
import shutil
import subprocess

from experiments.short_pulse_repair.patch import apply


def run(source, output):
    output = Path(output); output.mkdir(parents=True, exist_ok=False)
    raw = Path(source).read_bytes()
    cases = []
    # Exhaust all three Boolean snapshots, ownership and edge subscriptions,
    # on each physical line; compare to sequence semantics, never implementation.
    for pin, orig, cap, gpio, owned, mode in itertools.product(
            range(16), range(2), range(2), range(2), range(2), ('rise', 'fall', 'both', 'none')):
        bit = 1 << pin
        flags = bit if owned else (1 << ((pin + 1) % 16))
        rise = bit if mode in ('rise', 'both') else 0
        fall = bit if mode in ('fall', 'both') else 0
        sequence = [orig, cap, gpio] if owned else [orig, gpio]
        transitions = list(zip(sequence, sequence[1:]))
        expected = int(any((a < b and rise) or (a > b and fall) for a, b in transitions))
        # The both-edge API coalesces to one notification; direction is not
        # proven by this shim (real Linux controls check cdev's final label).
        cases.append(dict(name=f'pin{pin}-O{orig}C{cap}G{gpio}-owned{owned}-{mode}',
            args=[orig*bit, flags, cap*bit, 0, 0, gpio*bit, rise, fall, 0],
            expected={pin: expected}, reads=5, cached=gpio*bit))
    for fail in range(1, 6):
        cases.append(dict(name=f'read-error-{fail}', args=[0, 1, 1, 0, 0, 0, 1, 0, fail],
            expected={}, reads=fail, cached=0))
    cases += [
        dict(name='zero-INTF-stale-capture', args=[0,0,0xffff,0,0,0,0xffff,0,0], expected={}, reads=1, cached=0),
        dict(name='repeat-after-cleared-pulse', args=[0,1,0,0,0,0,1,0,0], expected={}, reads=5, cached=0),
        dict(name='persistent-repeat', args=[1,1,1,0,0,1,1,0,0], expected={}, reads=5, cached=1),
        dict(name='two-owned-pulses-banks', args=[0,0x101,0x101,0,0,0,0x101,0,0], expected={0:1,8:1}, reads=5, cached=0),
        dict(name='two-owned-pulses-same-bank', args=[0,3,3,0,0,0,3,0,0], expected={0:1,1:1}, reads=5, cached=0),
        dict(name='unflagged-pulse-not-attributed', args=[0,1,3,0,0,0,3,0,0], expected={0:1}, reads=5, cached=0),
        dict(name='unflagged-persistent-current-change', args=[0,1,3,0,0,2,3,0,0], expected={0:1,1:1}, reads=5, cached=2),
        dict(name='level-mode-unchanged', args=[0,1,1,1,0,0,1,0,0], expected={}, reads=5, cached=0),
        dict(name='level-high-unchanged', args=[0,1,1,1,0,1,0,0,0], expected={0:1}, reads=5, cached=1),
    ]
    report = dict(schema='short-pulse-repair-handler-controls-v1', scope='compiled exact handler snapshots; no kernel or bus',
                  count=len(cases), variants={})
    for variant, content in [('complete_fix', raw), ('capture_fix', apply(raw))]:
        work = output/variant; work.mkdir()
        (work/'source.c').write_bytes(content)
        handler = re.findall(rb'^static irqreturn_t mcp23s08_irq\(int irq, void \*data\)\n\{.*?^\}\n', content, re.M|re.S)
        if len(handler) != 1: raise ValueError('handler extraction not unique')
        (work/'handler.inc').write_bytes(handler[0])
        shutil.copy2(Path(__file__).with_name('handler_harness.c'), work/'harness.c')
        command=['cc','-std=c11','-O2','-Wall','-Wextra','-Werror','-Wno-unused-parameter',str(work/'harness.c'),'-o',str(work/'handler')]
        result=subprocess.run(command,text=True,capture_output=True)
        (work/'compile.log').write_text(result.stdout+result.stderr); result.check_returncode()
        result=subprocess.run([str(work/'handler')], input=''.join(' '.join(map(str,c['args']))+'\n' for c in cases),text=True,capture_output=True,check=True)
        (work/'raw.txt').write_text(result.stdout)
        rows=[list(map(int,line.split())) for line in result.stdout.splitlines()]
        if len(rows)!=len(cases): raise ValueError('control reply count')
        mismatches=[]
        for case,row in zip(cases,rows):
            expected=[0,case['cached'],case['reads']]+[case['expected'].get(p,0) for p in range(16)]
            if row!=expected: mismatches.append(dict(name=case['name'],expected=expected,observed=row))
        report['variants'][variant]=dict(command=command, source_sha256=hashlib.sha256(content).hexdigest(),
            binary_sha256=hashlib.sha256((work/'handler').read_bytes()).hexdigest(), mismatches=mismatches)
    report['status']='passed' if not report['variants']['capture_fix']['mismatches'] else 'failed'
    report['limitations']=['Unflagged completed pulse intentionally not attributed.', 'One snapshot cannot count repeated toggles between samples.', 'At most one nested notification per pin/service.']
    (output/'cases.json').write_text(json.dumps(cases,indent=2)+'\n')
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    return report
