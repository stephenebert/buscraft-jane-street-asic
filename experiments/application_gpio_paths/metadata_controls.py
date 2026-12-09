# SPDX-License-Identifier: Apache-2.0
"""Replay real V2 application records and reject altered ABI metadata."""
import json
from pathlib import Path
import re
from experiments.application_gpio_paths.audit import check_metadata
from experiments.race_window.audit_console_v2 import normalize_console


def run(output):
    output = Path(output)
    plan = json.loads((output / 'plan.json').read_text())
    accepted = []
    rejected = []
    for spec in plan['cases']:
        if spec['abi'] != 'v2':
            continue
        for variant in plan['variants']:
            name = variant + '-' + spec['id']
            raw = (output / 'matrix' / name / 'console.log').read_text()
            console, _ = normalize_console(raw)
            ids = [int(x) for x in re.findall(r'^LI_EVENT id=(\d+) timestamp=\d+\r?$', console, re.M)]
            rows = check_metadata(console, spec, ids)
            accepted.append({'case': name, 'records': len(rows)})
            if not rows:
                continue
            first = re.search(r'^AP_V2 .*\r?$', console, re.M).group(0)
            variants = {
                'wrong-line': console.replace(first, first.replace('offset=0', 'offset=1'), 1),
                'wrong-request-sequence': console.replace(first, first.replace('seqno=1', 'seqno=2', 1), 1),
                'wrong-line-sequence': console.replace(first, first.replace('line_seqno=1', 'line_seqno=2'), 1),
                'wrong-timestamp': console.replace(first, re.sub(r'timestamp=\d+', 'timestamp=0', first), 1),
                'missing-record': console.replace(first, '', 1),
                'duplicate-record': console + first + '\n',
            }
            for fault, altered in variants.items():
                try:
                    check_metadata(altered, spec, ids)
                except (ValueError, AssertionError) as error:
                    rejected.append({'case': name, 'control': fault, 'reason': str(error)})
                else:
                    raise ValueError('Control escaped: ' + name + '/' + fault)
    if len(accepted) != 20 or not rejected:
        raise ValueError('Incomplete V2 metadata controls')
    return {'schema': 'application-gpio-metadata-controls-v1', 'status': 'passed',
            'accepted': accepted, 'rejected': rejected,
            'scope': 'Saved real Linux application records with changed metadata. No new Linux execution.'}


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('run', type=Path)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    result = run(args.run)
    with args.output.open('x') as stream:
        stream.write(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'status': result['status'], 'accepted': len(result['accepted']), 'rejected': len(result['rejected'])}))
