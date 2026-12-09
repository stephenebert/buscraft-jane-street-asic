# SPDX-License-Identifier: Apache-2.0
"""Fresh-run framing adapter for two exact Linux 5.13 printk messages.

The retained adapter stays byte-identical for historical evidence. This adapter
must be frozen before execution. It preserves complete RPC JSON bytes and raw
logs, and retains the original audit, wire checks and prediction comparison.
The second message comes from kernel/sched/rt.c in pinned Linux 50bdc4d44110.
It reports guest scheduling throttling, not a modeled protocol outcome.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sys

from experiments.race_window import audit_console as retained

RETAINED_SHA256 = '9663eefbda050034b71950961bfcee104545e7d647366c936ed2621b3258190d'
BASE_SHA256 = '9635b542d30707c198083436f183a73ab66e55551c1858f4b249a481a09366dc'
SCHEDULER_SUFFIX = 'sched: RT throttling activated'
SUFFIXES = (retained.SUFFIX, SCHEDULER_SUFFIX)
SOURCE_KEY = 'experiments/race_window/audit_console_v2.py'
ORIGINAL_NORMALIZER = retained.normalize_console
frozen = retained.frozen


def check_helpers():
    frozen.require(frozen.sha(Path(retained.__file__)) == RETAINED_SHA256,
                   'retained console adapter changed')
    frozen.require(frozen.sha(Path(frozen.__file__)) == BASE_SHA256,
                   'retained race auditor changed')


def normalize_console(console):
    output = []
    changes = []
    decoder = json.JSONDecoder()
    for number, raw_line in enumerate(console.splitlines(keepends=True), 1):
        body = raw_line.rstrip('\r\n')
        ending = raw_line[len(body):]
        prefix = next((p for p in retained.PREFIXES if body.startswith(p)), None)
        if prefix is None:
            output.append(raw_line)
            continue
        payload = body[len(prefix):]
        value, end = decoder.raw_decode(payload)
        frozen.require(isinstance(value, dict), 'console RPC JSON is not an object')
        trailing = payload[end:]
        if not trailing.strip():
            output.append(raw_line)
            continue
        frozen.require(trailing in SUFFIXES,
                       'unrecognized trailing console text after complete RPC JSON')
        separator = ending or '\n'
        output.append(prefix + payload[:end] + separator + trailing + ending)
        changes.append(dict(line_number=number,
            raw_line_bytes_sha256=hashlib.sha256(raw_line.encode()).hexdigest(),
            record_type=prefix.strip(), rpc_id=value.get('id'),
            json_bytes_sha256=hashlib.sha256(payload[:end].encode()).hexdigest(),
            exact_suffix=trailing,
            action='split exact kernel suffix into separate line; preserve JSON byte-for-byte'))
    return ''.join(output), changes


@contextmanager
def adapted():
    check_helpers()
    frozen.require(retained.normalize_console is ORIGINAL_NORMALIZER,
                   'nested or already modified console normalizer')
    retained.normalize_console = normalize_console
    try:
        yield
    finally:
        retained.normalize_console = ORIGINAL_NORMALIZER


def check_freeze(manifest):
    check_helpers()
    frozen.require(manifest.get(SOURCE_KEY) == frozen.sha(Path(__file__)),
                   'fresh framing adapter was not frozen before execution or changed')
    frozen.require(manifest.get('experiments/race_window/audit_console.py') == RETAINED_SHA256,
                   'retained adapter was not frozen unchanged')


def audit(directory, original_report):
    directory = Path(directory)
    check_freeze(frozen.read(directory / 'source-manifest.json'))
    with adapted():
        report = retained.audit(directory, original_report)
    framing = report['post_observation_parser_repair']
    framing.update(schema='race-window-exact-console-suffix-adapter-v2',
        development_stage='Both exact suffixes and this adapter were frozen before this execution',
        adapter_source_sha256=frozen.sha(Path(__file__)),
        retained_adapter_source_sha256=RETAINED_SHA256,
        exact_allowed_suffixes=list(SUFFIXES),
        rule='Split one listed exact suffix after complete RPC JSON; reject unknown, truncated, duplicated or additional trailing content.',
        scheduler_message_source='Linux 50bdc4d44110acb5f45670227b16b9fbbaf08527 kernel/sched/rt.c:974')
    framing.pop('exact_allowed_suffix', None)
    return report


def controls(directory):
    """Exercise the new parser against real evidence, without requalifying it."""
    directory = Path(directory)
    with adapted():
        report = retained.controls(directory)
    spec = next(c for c in frozen.read(directory / 'plan.json')['cases']
                if c['id'] == 'delay_0120us')
    case = directory / ('old-' + spec['id'])
    obs = frozen.read(case / 'wire/observations.json')
    console, _ = normalize_console((case / 'console.log').read_text())
    baseline = retained.ORIGINAL_OBSERVE(obs, 'old', spec, console)
    positive = []
    negative = []

    def attach(prefix, tail, alter_json=False):
        lines = console.splitlines(keepends=True)
        i = next(i for i, line in enumerate(lines) if line.startswith(prefix))
        body = lines[i].rstrip('\r\n')
        ending = lines[i][len(body):]
        if alter_json:
            payload = json.loads(body[len(prefix):])
            payload['id'] += 1
            body = prefix + json.dumps(payload, separators=(',', ':'))
        lines[i] = body + tail + ending
        return ''.join(lines)

    def observe(text):
        normalized, _ = normalize_console(text)
        return retained.ORIGINAL_OBSERVE(obs, 'old', spec, normalized)

    for prefix in retained.PREFIXES:
        frozen.require(observe(attach(prefix, SCHEDULER_SUFFIX)) == baseline,
                       'scheduler suffix changed audited observations')
        positive.append(dict(name='exact scheduler suffix after ' + prefix.strip(),
                             passed=True, audited_result_identical=True))
    for name, tail, altered in (
        ('truncated scheduler suffix', SCHEDULER_SUFFIX[:-1], False),
        ('wrong scheduler suffix', SCHEDULER_SUFFIX.replace('RT', 'rt'), False),
        ('extra text after scheduler suffix', SCHEDULER_SUFFIX + ' extra', False),
        ('duplicate scheduler suffix', SCHEDULER_SUFFIX * 2, False),
        ('second JSON before scheduler suffix', '{}' + SCHEDULER_SUFFIX, False),
        ('changed RPC ID hidden by scheduler suffix', SCHEDULER_SUFFIX, True)):
        try:
            observe(attach('LI_RESPONSE ', tail, altered))
        except (ValueError, KeyError, IndexError) as error:
            negative.append(dict(name=name, rejected=True, reason=str(error)))
        else:
            raise AssertionError('framing control accepted: ' + name)
    report['new_framing_controls'] = dict(positive=positive, negative=negative)
    report['total_rejected_count'] += len(negative)
    report['total_positive_control_count'] += len(positive)
    report['adapter_source_sha256'] = frozen.sha(Path(__file__))
    report['retained_adapter_source_sha256'] = RETAINED_SHA256
    report['exact_allowed_suffixes'] = list(SUFFIXES)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--original-report', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--controls-output', type=Path, required=True)
    parser.add_argument('--controls-only', action='store_true',
                        help='test the parser against existing evidence without requalifying it')
    args = parser.parse_args()
    for path in (args.output, args.controls_output):
        if path is not None:
            frozen.require(not path.exists(), 'refusing existing report: ' + str(path))
    if not args.controls_only:
        frozen.require(args.original_report is not None and args.output is not None,
                       'full audit requires original report and output')
        try:
            result = audit(args.directory, args.original_report)
        except Exception as error:
            result = dict(status='qualification_failed', error=str(error),
                          adapter_source_sha256=frozen.sha(Path(__file__)))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + '\n')
        if result['status'] != 'qualified':
            print(json.dumps(result))
            sys.exit(1)
    result = controls(args.directory)
    args.controls_output.parent.mkdir(parents=True, exist_ok=True)
    args.controls_output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(dict(status=result['status'], rejected=result['total_rejected_count'],
                         positive=result['total_positive_control_count'])))
