#!/usr/bin/env python3
"""Verify saved decision-check evidence without rerunning a simulator or solver."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


def need(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def waveform(path):
    """Read the declared binary signals in a Yosys SAT VCD witness."""
    names, values, rows = {}, {}, []
    active = False
    for line in path.read_text().splitlines():
        line = line.strip()
        if line.startswith('$var '):
            fields = line.split()
            names[fields[3]] = fields[4].lstrip('\\')
        elif line.startswith('#'):
            if active:
                rows.append(dict(values))
            active = True
        elif active and line and line[0] in 'bB':
            word, symbol = line[1:].split()
            values[names[symbol]] = int(word, 2) if set(word) <= {'0','1'} else None
        elif active and line and line[0] in '01xXzZ':
            values[names[line[1:]]] = int(line[0]) if line[0] in '01' else None
    if active:
        rows.append(dict(values))
    return rows


def verify(directory):
    plan, result = read(directory/'plan.json'), read(directory/'result.json')
    need(result['status'] == 'passed', 'execution did not pass')
    need(sha(directory/'plan.json') == result['plan_sha256'], 'plan identity differs')
    for name, digest in plan['source_files'].items():
        need(sha(directory/'source'/name) == digest, 'captured source differs: '+name)
    need(sha(directory/'image.json') == plan['image_sha256'], 'image identity differs')
    spec = importlib.util.spec_from_file_location('captured_runner', directory/'source/experiments/reply_sequence_formal/run.py')
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    program = runner.image()
    image = read(directory/'image.json')
    need(program.words == image['words'] and program.labels == image['labels'], 'image regeneration differs')
    need(hashlib.sha256(b''.join(w.to_bytes(2, 'little') for w in program.words)).hexdigest() == image['sha256'], 'firmware byte hash differs')
    core = (directory/'source/src/flex_core.v').read_text()
    need(sha(directory/'source/src/flex_core.v') == plan['core_sha256'], 'core identity differs')
    need(len(plan['jobs']) == len(result['jobs']) == 24, 'formal job inventory differs')
    positives = covers = 0
    mutations, warnings = [], []
    for task, observed in zip(plan['jobs'], result['jobs']):
        name = task['name']; job = directory/'jobs'/name
        need(name == observed['name'] and observed['status'] == 'passed', 'job result differs: '+name)
        for path, digest in task['inputs'].items():
            need(sha(job/path) == digest, 'job input differs: '+name+'/'+path)
        words = list(program.words)
        if 'mutation' in task:
            mutation = task['mutation']
            need(words[mutation['address']] == mutation['original'], 'mutation original differs')
            words[mutation['address']] = mutation['replacement']
        need((job/'model.v').read_text() == runner.instrument(core, words, program.labels, task), 'generated core instrumentation differs')
        proof = observed['proof']
        need(proof['returncode'] == 0 and not proof['timed_out'], 'proof command failed')
        need(sha(job/'prove.log') == proof['log_sha256'], 'proof log identity differs')
        need(read(job/'prove.log.command.json') == proof, 'command receipt differs')
        raw = (job/'prove.log').read_text()
        marker = ('SAT proof finished - model found: FAIL!' if 'mutation' in task
                  else 'SAT proof finished - no model found: SUCCESS!')
        need(marker == observed['expected_marker'] and marker in raw, 'raw proof outcome differs')
        warnings.extend(dict(job=name, warning=w) for w in proof['warnings'])
        if 'mutation' in task:
            for path, digest in observed['counterexample_sha256'].items():
                need(sha(job/path) == digest, 'counterexample identity differs')
            rows = waveform(job/'counterexample.vcd')
            changes = [(a, b) for a, b in zip(rows, rows[1:])
                       if a['dut.received'] is not None and b['dut.received'] is not None
                       and a['dut.received'] != b['dut.received']]
            initial = next(r['dut.formal_initial_index'] for r in rows if r['dut.formal_initial_index'] is not None)
            if name == 'mutant-no-advance':
                need(initial < 2 and not changes, 'no-advance counterexample has unexpected mechanism')
                need(any(r['dut.pc'] == 81 for r in rows), 'no-advance trace never reaches index write')
                need(any(r['dut.pc'] == 6 and r['dut.received'] == initial and r['dut.formal_age'] >= 20 for r in rows), 'no-advance trace does not settle at unchanged index')
            else:
                need(initial < 2 and len(changes) == 1, 'bad-commit trace lacks one erroneous increment')
                before, after = changes[0]
                need(before['dut.pc'] == 81 and after['dut.received'] == initial+1, 'bad-commit increment is not the commit write')
                branch_pc = 13 if name == 'mutant-abort-commits' else 73
                need(any(a['dut.pc'] == branch_pc and b['dut.pc'] == 74 for a,b in zip(rows,rows[1:])), 'mutated branch did not reach commit')
            mutations.append(dict(name=name, initial_index=initial, index_changes=len(changes), mechanism_checked=True))
        else:
            positives += 1
            need(len(task['covers']) == len(observed['covers']), 'cover inventory differs')
            for requested, covered in zip(task['covers'], observed['covers']):
                name_c = requested['name']; receipt = covered['command']
                need(name_c == covered['name'] and covered['reachable_witness'], 'missing reachability witness')
                need(receipt['returncode'] == 0 and not receipt['timed_out'], 'cover command failed')
                log = job/(name_c+'.log')
                need(sha(log) == receipt['log_sha256'] and 'SAT solving finished - model found:' in log.read_text(), 'raw cover differs')
                need(read(job/(name_c+'.log.command.json')) == receipt, 'cover command receipt differs')
                for path, digest in covered['witness_sha256'].items():
                    need(sha(job/path) == digest, 'cover witness identity differs')
                rows = waveform(job/('witness-'+name_c+'.vcd'))
                need(rows[-1]['dut.formal_witness'] == 1, 'cover does not reach terminal witness')
                if name_c.startswith('index-'):
                    need(rows[-1]['dut.formal_initial_index'] == int(name_c[6:]), 'covered index differs')
                warnings.extend(dict(job=name, cover=name_c, warning=w) for w in receipt['warnings'])
                covers += 1
    need(positives == 21 and covers == 62 and len(mutations) == 3, 'accepted check counts differ')
    witness = result['public_witness']; path = directory/'public-witness'
    need(witness['status'] == 'passed' and read(path/'result.json') == witness, 'core-port witness result differs')
    for file, digest in witness['files'].items():
        need(sha(path/file) == digest, 'core-port witness file differs: '+file)
    need(witness['compile']['returncode'] == witness['simulation']['returncode'] == 0, 'core-port witness command failed')
    need('PUBLIC_REPLY_WITNESS_PASS' in (path/'simulation.log').read_text(), 'core-port completion missing')
    audit = runner.audit_public(path, program.words)
    need(audit == witness['audit'], 'independent pin-trace audit differs')
    return dict(schema='buscraft-reply-decision-verification-v1', status='passed',
                source_commit=plan['source_commit'], core_sha256=plan['core_sha256'],
                firmware_sha256=image['sha256'], plan_sha256=sha(directory/'plan.json'),
                result_sha256=sha(directory/'result.json'),
                positive_bounded_jobs=positives, satisfying_covers=covers,
                mutation_controls=mutations, core_port_witness=audit, warnings=warnings,
                limits=plan['limits'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    need(not args.output.exists(), 'preserve existing receipt; choose a new output path')
    result = verify(args.input.resolve())
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True)+'\n')
    print(json.dumps({k: result[k] for k in ('status','positive_bounded_jobs','satisfying_covers')}))


if __name__ == '__main__':
    main()
