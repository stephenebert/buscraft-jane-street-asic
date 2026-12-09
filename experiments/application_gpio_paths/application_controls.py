# SPDX-License-Identifier: Apache-2.0
"""Reject altered application meaning without relying on a changed file hash."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

CHECK = r'''
import json
from pathlib import Path
import sys
from unittest.mock import patch
run, copied, case_name, kind = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4]
sys.path.insert(0, str(run / 'sources'))
from experiments.application_gpio_paths.audit import audit
original_read = Path.read_text
replacement = copied.read_text()
target = (run / 'matrix' / case_name / 'console.log').resolve()
def read_control(path, *args, **kwargs):
    if path.resolve() == target:
        return replacement
    return original_read(path, *args, **kwargs)
with patch.object(Path, 'read_text', read_control):
    report = audit(run)
if kind in ('wrong-live-value', 'wrong-logical-direction'):
    expected = 'live value differs from actual GPIO wire response' if kind == 'wrong-live-value' else 'not requested edge'
    rows = [row for row in report['qualification_failures'] if row['case'] == case_name]
    if len(rows) != 1 or rows[0]['error'] != expected:
        raise ValueError('Control did not reach its application/wire assertion')
    if report['qualified_cases'] != 23 or len(report['qualification_failures']) != 1:
        raise ValueError('Unexpected qualification failure outside the control')
    rejection = rows
else:
    rows = [row for row in report['requirement_mismatches']
            if row['case'] == case_name and row['field'] == 'event_sequence']
    if len(rows) != 1 or rows[0]['predicted'] == rows[0]['observed']:
        raise ValueError('Event control did not reach the ordered-event assertion')
    if report['qualified_cases'] != 24 or report['qualification_failures']:
        raise ValueError('Event control failed for a reason other than application meaning')
    rejection = rows
if report['candidate_requirements'] != 'unmet':
    raise ValueError('Altered candidate was accepted')
print(json.dumps({'control': kind, 'case': case_name, 'status': 'rejected', 'reason': rejection}))
'''


def run(directory, output):
    directory = Path(directory).resolve()
    output = Path(output)
    output.mkdir()
    original = json.loads((directory / 'audit.json').read_text())
    if original['status'] != 'qualified' or original['candidate_requirements'] != 'met':
        raise ValueError('Controls need the qualified original observations')
    controls = (
        ('wrong-logical-direction', 'edge_snapshot-v2-low-rising-pulse'),
        ('wrong-logical-order', 'edge_snapshot-v2-low-both-1500us'),
        ('wrong-live-value', 'edge_snapshot-v2-low-falling-persistent'),
    )
    reports = []
    for kind, case in controls:
        source = directory / 'matrix' / case / 'console.log'
        text = source.read_text()
        if kind == 'wrong-logical-direction':
            altered, count = re.subn(r'LI_EVENT id=1 timestamp=', 'LI_EVENT id=2 timestamp=', text)
            if count != 1:
                raise ValueError('Wrong direction control source differs')
        elif kind == 'wrong-logical-order':
            seen = re.findall(r'LI_EVENT id=(\d+) timestamp=', text)
            if seen != ['2', '1']:
                raise ValueError('Wrong order control source differs')
            altered = re.sub(r'LI_EVENT id=(\d+) timestamp=',
                             lambda m: 'LI_EVENT id=' + str(3 - int(m[1])) + ' timestamp=', text)
        else:
            altered, count = re.subn(r'BE_LIVE value=0', 'BE_LIVE value=1', text)
            if count != 1:
                raise ValueError('Wrong live-value control source differs')
        copied = output / (kind + '.log')
        copied.write_text(altered)
        result = subprocess.run([sys.executable, '-B', '-c', CHECK, str(directory), str(copied.resolve()), case, kind],
                                text=True, capture_output=True)
        (output / (kind + '-audit.log')).write_text(result.stdout + result.stderr)
        if result.returncode:
            raise ValueError('Application control audit failed: ' + kind + ': ' + result.stderr[-2000:])
        report = json.loads(result.stdout)
        report.update(original_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                      copied_sha256=hashlib.sha256(copied.read_bytes()).hexdigest())
        reports.append(report)
    summary = {
        'schema': 'application-gpio-oracle-controls-v1', 'status': 'passed', 'rejected': reports,
        'scope': 'Three copied real console records. The unchanged frozen full auditor reads only the target console from the copied control in memory; file bytes and their hashes are left intact. Rejection must come from requested-edge, ordered-event or live-wire assertions. No new Linux execution or integrity-check claim.',
        'controller_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    (output / 'report.json').write_text(json.dumps(summary, indent=2) + '\n')
    return summary


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = run(args.directory, args.output)
    print(json.dumps({'status': report['status'], 'rejected': len(report['rejected'])}))
