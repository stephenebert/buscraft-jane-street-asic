# SPDX-License-Identifier: Apache-2.0
"""Check that the evidence auditor rejects three deliberate trace mutations."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import traceback

from experiments.controller_latency.audit import audit


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    source, out = args.source.resolve(), args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    assert audit(source)['passed']
    results = []
    for kind in ('accepted_upload_word', 'modeled_api_duration', 'uart_edge'):
        dest = out/kind
        shutil.copytree(source, dest)
        marks = json.loads((dest/'marks.json').read_text())
        stages = {mark['stage']: mark for mark in marks if mark['case'] == 'mcp_watchdog_64'}
        if kind == 'accepted_upload_word':
            path = dest/'acks.json'
            values = json.loads(path.read_text())
            row = next(row for row in values if
                stages['peer']['pins']['t_ps'] < row['t_ps'] < stages['upload']['pins']['t_ps']
                and row['ui_in'] >> 1 & 3 == 0)
            row['ui_in'] ^= 16
            description = 'Flip one low-nibble bit of an accepted target upload command.'
        elif kind == 'modeled_api_duration':
            path = dest/'rpc.json'
            values = json.loads(path.read_text())
            row = next(row for row in values if row['request']['op'] == 'wait_us')
            row['request']['us'] += 1
            description = 'Add one microsecond to a recorded API wait without changing elapsed pin time.'
        else:
            path = dest/'outputs.json'
            values = json.loads(path.read_text())
            index = next(index for index, (before, after) in enumerate(zip(values, values[1:]), 1)
                if stages['peer']['pins']['t_ps'] < after['t_ps'] < stages['upload']['pins']['t_ps']
                and (before['uio_out'] ^ after['uio_out']) & 16)
            values[index]['t_ps'] += 1_000_000
            description = 'Move a running UART transition one microsecond into the expected bit interior.'
        before = sha(path)
        path.write_text(json.dumps(values, indent=2)+'\n')
        try:
            audit(dest)
        except AssertionError:
            failure = traceback.format_exc()
            (dest/'expected-rejection.txt').write_text(failure)
        else:
            raise AssertionError('mutated evidence accepted: '+kind)
        results.append(dict(name=kind, rejected=True, description=description,
                            file=path.name, before_sha256=before, after_sha256=sha(path)))
    guard = subprocess.run([sys.executable, '-O', '-m', 'experiments.controller_latency.audit',
                            str(source)], text=True, capture_output=True)
    (out/'optimized-python.log').write_text(guard.stdout+guard.stderr)
    assert guard.returncode != 0 and 'requires Python assertions' in guard.stderr
    assert audit(source)['passed']
    summary = dict(passed=True, source=str(source), unmodified_source_passed_before_and_after=True,
                   controls=results, optimized_python_rejected=True,
                   auditor_sha256=sha(Path(__file__).with_name('audit.py')))
    (out/'summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    print(json.dumps(summary))


if __name__ == '__main__':
    main()
