#!/usr/bin/env python3
"""Independent standalone RTL runner; does not import models or old fixtures."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def expected_inputs(command, phase, offset, gap):
    """Build an independent declarative pin-event oracle in 3125 ps units."""
    cs = offset * 16 + phase
    changes = {cs: {3: 0, 0: command >> 7}}
    def put(cycles, pin, value):
        changes.setdefault(cs + cycles * 16, {})[pin] = value
    for bit in range(8):
        put(12 + 24 * bit, 2, 1)
        put(24 + 24 * bit if bit < 7 else 182, 2, 0)
        if bit < 6:
            put(24 + 24 * bit, 0, (command >> (6 - bit)) & 1)
    put(179, 0, command & 1)
    put(182, 0, 1 - (command & 1))
    for bit in range(8):
        put(180 + gap + 24 * bit, 2, 1)
        put(192 + gap + 24 * bit, 2, 0)
    put(368 + gap, 3, 1)
    put(368 + gap, 0, 0)
    state = 8
    result = [[-15, state]]
    for tick, pins in sorted(changes.items()):
        updated = state
        for pin, value in pins.items():
            updated = (updated & ~(1 << pin)) | (value << pin)
        if updated != state:
            result.append([tick, updated])
        state = updated
    return result


def assess(row):
    errors = []
    expected = expected_inputs(row['command'], row['phase'], row['offset'], row['gap'])
    rises = [t for (_, before), (t, after) in zip(row['input_transitions'], row['input_transitions'][1:])
             if not before & 4 and after & 4 and not after & 8]
    observed_command = 0
    for t in rises[:8]:
        pins = next(p for tt, p in row['input_transitions'] if tt == t)
        observed_command = (observed_command << 1) | (pins & 1)
    row['waveform_ok'] = (row['input_transitions'] == expected and len(rises) == 16
                          and observed_command == row['command'] and row['sample'] == rises[8:])
    if not row['waveform_ok']:
        errors.append('waveform')
    for field in ('fault', 'error'):
        if row[field]:
            errors.append(field)
    for field in ('paused', 'released', 'ownership'):
        if not row[field]:
            errors.append(field)
    if row['response'] != (128 if row['command'] == 165 else 0):
        errors.append('response')
    if row['rx'] != row['command']:
        errors.append('readback')
    if row['samples'] != 8 or row['enabled'] != [1] * 8:
        errors.append('enabled')
    for field in ('setup', 'hold'):
        if len(row[field]) != 8 or min(row[field]) < 16:
            errors.append(field)
    row['violations'] = errors
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--programs', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--gap', type=int, choices=(6, 7), default=6)
    parser.add_argument('--shift-first-reply', action='store_true')
    parser.add_argument('--image', action='append', help='Select image(s); default all')
    parser.add_argument('--command', type=int, choices=range(256), help='One-command smoke run')
    parser.add_argument('--iverilog', type=Path, default=ROOT/'build/tools/oss-cad-suite/bin/iverilog')
    parser.add_argument('--vvp', type=Path, default=ROOT/'build/tools/oss-cad-suite/bin/vvp')
    args = parser.parse_args()
    programs = json.loads(args.programs.read_text())
    if not isinstance(programs, dict) or not programs:
        parser.error('Program file must be a nonempty object')
    for name, words in programs.items():
        if not re.fullmatch(r'[A-Za-z0-9_-]+', name) or not isinstance(words, list) or not 1 <= len(words) <= 64 or any(type(w) is not int or not 0 <= w <= 65535 for w in words):
            parser.error('Invalid program name or words')
    names = args.image or list(programs)
    if len(names) != len(set(names)) or any(n not in programs for n in names):
        parser.error('Unknown or duplicate image')
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    sources = [ROOT/'experiments/rtl/spi_g6_tb.v', ROOT/'src/project.v', ROOT/'src/programmable_output.v']
    checked_inputs = [*sources, Path(__file__).resolve(), args.programs.resolve()]
    before = {str(p): digest(p) for p in checked_inputs}
    report = dict(schema='spi-g6-independent-rtl-v1', status='running', units_ps=3125, gap=args.gap,
                  shift_first_reply=args.shift_first_reply, command_filter=args.command,
                  programs_sha256=digest(args.programs), sources={str(p.relative_to(ROOT)): digest(p) for p in sources},
                  runner_sha256=digest(Path(__file__)), input_hashes_before=before, images={})
    started = time.monotonic()
    report_path = out/'report.json'
    def save_report():
        report['elapsed_seconds'] = time.monotonic()-started
        report['input_hashes_after'] = {str(p): digest(p) if p.exists() else None for p in checked_inputs}
        report['inputs_unchanged'] = report['input_hashes_after'] == before
        report_path.write_text(json.dumps(report, indent=2)+'\n')
    save_report()
    def run(argv, log):
        command = [str(a) for a in argv]
        try:
            with log.open('w') as f:
                done = subprocess.run(command, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, timeout=600)
            if done.returncode:
                raise RuntimeError('Tool exited '+str(done.returncode))
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            report.update(status='tool_error', tool_error={'command': command, 'log': log.name,
                                                          'type': type(exc).__name__, 'message': str(exc)})
            save_report()
            raise RuntimeError('Tool failed; see '+str(log)) from exc
    report['tool_versions'] = {}
    for name, executable in [('iverilog', args.iverilog), ('vvp', args.vvp)]:
        version_log = out/(name+'-version.log')
        run([executable, '-V'], version_log)
        report['tool_versions'][name] = dict(path=str(executable.resolve()), output=version_log.read_text())
    save_report()
    run([args.iverilog, '-g2012', '-s', 'spi_g6_tb', '-o', out/'simulation.vvp', *sources], out/'compile.log')
    all_rows = []
    for name in names:
        hexfile = out/(name+'.hex')
        hexfile.write_text(''.join('%04x\n' % w for w in programs[name]))
        raw = out/(name+'.raw.jsonl')
        argv = [args.vvp, out/'simulation.vvp', '+hex='+str(hexfile), '+raw='+str(raw),
                '+image='+name, '+words='+str(len(programs[name])), '+gap='+str(args.gap),
                '+shift='+str(int(args.shift_first_reply))]
        if args.command is not None:
            argv.append('+command='+str(args.command))
        run(argv, out/(name+'.log'))
        rows = [assess(json.loads(line)) for line in raw.read_text().splitlines()]
        commands = range(256) if args.command is None else [args.command]
        matrix = {(c, p, o) for c in commands for p in (0, 1, 8, 15) for o in (32, 47)}
        identities = [(r['command'], r['phase'], r['offset']) for r in rows]
        if set(identities) != matrix or len(rows) != len(matrix) or any(r['image'] != name or r['gap'] != args.gap for r in rows):
            raise RuntimeError('Incomplete or misidentified matrix for '+name)
        metrics = out/(name+'.jsonl')
        metrics.write_text(''.join(json.dumps(r, separators=(',', ':'))+'\n' for r in rows))
        all_rows.extend(rows)
        failures = [r for r in rows if r['violations']]
        report['images'][name] = dict(cases=len(rows), passed=len(rows)-len(failures), failed=len(failures),
            waveform_failures=sum(not r['waveform_ok'] for r in rows),
            min_setup_units=min(min(r['setup']) for r in rows), min_hold_units=min(min(r['hold']) for r in rows),
            failures=[{k:r[k] for k in ('command','phase','offset','violations')} for r in failures],
            metrics=metrics.name, metrics_sha256=digest(metrics), raw_sha256=digest(raw))
    report['all_waveforms_valid'] = all(x['waveform_failures']==0 for x in report['images'].values())
    observations = out/'observations.jsonl'
    observations.write_text(''.join(json.dumps(r, separators=(',', ':'))+'\n' for r in all_rows))
    report['observations_file'] = observations.name
    report['observations_sha256'] = digest(observations)
    report['status'] = 'complete' if report['all_waveforms_valid'] else 'waveform_error'
    save_report()
    if not report['inputs_unchanged']:
        report['status'] = 'input_changed'
        save_report()
        return 3
    print(json.dumps({n: {k:v[k] for k in ('cases','passed','failed','waveform_failures')} for n,v in report['images'].items()}))
    # Program failures are observations; malformed stimuli are an experiment error.
    return 0 if report['all_waveforms_valid'] else 2


if __name__ == '__main__':
    sys.exit(main())
