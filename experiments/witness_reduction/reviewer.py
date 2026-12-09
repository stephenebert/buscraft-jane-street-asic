#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Execute the frozen reduction pilot inside an already attested reviewer container.

The historical Docker replay remains unchanged. This adapter uses fresh source
snapshots and direct simulator subprocesses; no earlier replay cache is loaded.
The October 17 helper profile is separately pinned; firmware identities remain
those of the original pilot. New execution is required for a current verdict.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.witness_reduction import replay
from experiments.witness_reduction.grammar import size
from experiments.witness_reduction.reduce import reduce_history

HERE = 'experiments/witness_reduction/'
INPUTS = tuple(replay.INPUTS) + ('tools/hardware_profile.py', 'tools/retained_source_versions.py',
    'tools/evidence_source_policy.py') + tuple(HERE + n for n in ('reviewer.py', 'reviewer_audit.py', 'viewer.py'))
ALGORITHMS = ('ordinary', 'event_priority')
sha, read, save = replay.digest, replay.read, replay.save


def require(condition, message):
    if not condition:
        raise ValueError(message)


def prepare_runtime(output):
    """Bind this run to the outer container's actual immutable image identity."""
    for name in ('container-image.json', 'container-config.json'):
        shutil.copyfile(output.parent / name, output / name)
    image, config = (read(output / name)[0] for name in ('container-image.json', 'container-config.json'))
    require(image['Id'] == config['Image'], 'Inspected image differs from executed container')
    require(image['Os'] == 'linux' and image['Architecture'] == 'arm64', 'Unexpected reviewer platform')
    require(config['HostConfig']['NetworkMode'] == 'none' and config['HostConfig']['ReadonlyRootfs'] is True,
            'Reviewer container must be offline and read-only')
    mounts = {m['Destination']: m for m in config['Mounts']}
    require(str(ROOT) == '/work' and mounts['/work']['RW'] is False, 'Original source is not the read-only /work mount')
    require(mounts['/work/build/reviewer-output']['RW'] is True and
            mounts['/work/build/reviewer-output/source']['RW'] is False, 'Reviewer evidence/source mounts changed')
    require(output.is_relative_to(Path('/work/build/reviewer-output')), 'Output is outside attested evidence mount')
    tools = {}
    for name in ('iverilog', 'vvp'):
        path = Path('/opt/oss-cad-suite/bin') / name
        tools[name] = dict(path=str(path), sha256=sha(path), resolved_path=str(path.resolve()))
    runtime = dict(schema='release-witness-runtime-v1', mode='existing_readonly_reviewer_container',
        Id=image['Id'], Os=image['Os'], Architecture=image['Architecture'], network='none',
        source_container_path=str(ROOT), output_container_path=str(output), python_executable=sys.executable,
        image_sha256=sha(output / 'container-image.json'), config_sha256=sha(output / 'container-config.json'),
        tools=tools)
    save(output / 'runtime.json', runtime)
    return runtime


class ContainerOracle:
    """One source export and one private cache for one fixed reduction algorithm."""

    def __init__(self, output, runtime):
        self.output = Path(output).resolve()
        self.output.mkdir(exist_ok=False)
        self.snapshot = self.output / 'source'
        self.started = time.monotonic()
        self.runtime = dict(runtime, run_directory=str(self.output))
        self.requests, self.cache = [], {}
        self.execution_count = 0
        self.failed = self.finished = False
        self.manifest = {name: sha(ROOT / name) for name in INPUTS}
        from experiments.witness_reduction.reviewer_audit import FROZEN
        for name, checksum in FROZEN.items():
            require(self.manifest.get(name) == checksum, 'Frozen pilot source changed: ' + name)
        for name in INPUTS:
            target = self.snapshot / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
            target.chmod(0o444)
        for directory in sorted((p for p in self.snapshot.rglob('*') if p.is_dir()), reverse=True):
            directory.chmod(0o555)
        self.snapshot.chmod(0o555)
        save(self.output / 'source-manifest.json', self.manifest)
        save(self.output / 'runtime.json', self.runtime)
        shutil.copyfile(ROOT / HERE / 'plan.json', self.output / 'plan.json')
        (self.output / 'requests.jsonl').write_text('')
        (self.output / 'cases').mkdir()
        self.status('ready')

    @property
    def request_count(self):
        return len(self.requests)

    @property
    def cache_hits(self):
        return sum(r['cache_hit'] for r in self.requests)

    def unchanged(self):
        return all(sha(ROOT / n) == h == sha(self.snapshot / n) for n, h in self.manifest.items())

    def status(self, state, **fields):
        save(self.output / 'status.json', dict(status=state, request_count=self.request_count,
            execution_count=self.execution_count, cache_hits=self.cache_hits, **fields))

    def record(self, request):
        with (self.output / 'requests.jsonl').open('a') as stream:
            stream.write(json.dumps(request, sort_keys=True) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        self.requests.append(copy.deepcopy(request))

    def commands(self, directory, variant):
        worker = [sys.executable, '-B', '-I', str(self.snapshot / HERE / 'reviewer.py')]
        return dict(
            materialize=worker + ['--worker', 'materialize', '--case', str(directory), '--variant', variant],
            compile=['/opt/oss-cad-suite/bin/iverilog', '-g2012', '-s', 'bench', '-o',
                str(directory / 'simulation.vvp'), str(directory / 'bench.v'),
                str(self.snapshot / 'src/project.v'), str(self.snapshot / 'src/programmable_output.v')],
            simulation=['/opt/oss-cad-suite/bin/vvp', str(directory / 'simulation.vvp')],
            classify=worker + ['--worker', 'classify', '--case', str(directory)])

    def evaluate(self, actions, variant='original', purpose='search'):
        require(not self.finished and not self.failed, 'Oracle already finished or failed')
        require(variant in replay.PROGRAMS and purpose in ('search', 'certification', 'repair'), 'Unknown request')
        started = time.monotonic()
        actions = copy.deepcopy(actions)
        key = json.dumps(dict(actions=actions, variant=variant), sort_keys=True, separators=(',', ':'))
        request = dict(call_id=f'req{self.request_count + 1:06d}', actions=actions, variant=variant, purpose=purpose)
        if key in self.cache:
            result = dict(copy.deepcopy(self.cache[key]), call_id=request['call_id'], cache_hit=True,
                          elapsed_s=time.monotonic() - started)
            self.record(dict(request, **result))
            return result
        self.execution_count += 1
        evaluation_id = f'case{self.execution_count:06d}'
        directory = self.output / 'cases' / evaluation_id
        for leaf in ('programs', 'raw'):
            (directory / leaf).mkdir(parents=True)
        save(directory / 'actions.json', actions)
        commands = self.commands(directory, variant)
        save(directory / 'commands.json', commands)
        receipt = dict(schema='release-witness-case-v1', evaluation_id=evaluation_id, variant=variant,
            image=self.runtime['Id'], network='none', mode=self.runtime['mode'], cwd=str(directory),
            plan_sha256=replay.PLAN_SHA256, source_manifest_sha256=sha(self.output / 'source-manifest.json'),
            runtime_sha256=sha(self.output / 'runtime.json'), returncodes={step: None for step in commands})
        result = dict(call_id=request['call_id'], evaluation_id=evaluation_id, cache_hit=False,
                      case_path=str(directory.relative_to(self.output)))
        try:
            require(self.unchanged(), 'Source changed before replay')
            for step, command in commands.items():
                logfile = directory / ('classification.log' if step == 'classify' else step + '.log')
                with logfile.open('w') as log:
                    process = subprocess.run(command, cwd=directory, stdout=log, stderr=subprocess.STDOUT,
                                             timeout=300, check=False)
                receipt['returncodes'][step] = process.returncode
                require(process.returncode == 0, 'Replay subprocess failed: ' + str(logfile))
                if step == 'simulation':
                    text = logfile.read_text()
                    require('MATRIX_COMPLETE' in text and 'CASE_COMPLETE witness' in text, 'Simulation incomplete')
            require(self.unchanged(), 'Source changed during replay')
            classification = read(directory / 'classification.json')
            require(classification['classification'] in ('invalid', 'pass', 'same_fault', 'other_failure'),
                    'Unknown independent classification')
            result.update(classification=classification['classification'], audit=classification,
                size=read(directory / 'generation.json')['size'], elapsed_s=time.monotonic() - started)
            receipt.update(status='complete', elapsed_s=result['elapsed_s'], source_unchanged=True,
                           snapshot_unchanged=True)
        except Exception as error:
            self.failed = True
            result.update(classification='infrastructure_error', audit=None, size=None,
                          elapsed_s=time.monotonic() - started, error=str(error))
            receipt.update(status='infrastructure_error', elapsed_s=result['elapsed_s'], error=str(error),
                           source_unchanged=self.unchanged(), snapshot_unchanged=self.unchanged())
            self.seal_case(directory, receipt)
            self.record(dict(request, **result))
            self.status('infrastructure_error', error=str(error))
            raise
        self.seal_case(directory, receipt)
        self.record(dict(request, **result))
        self.cache[key] = copy.deepcopy(result)
        self.status('running')
        return result

    @staticmethod
    def seal_case(directory, receipt):
        receipt['artifact_sha256'] = {str(p.relative_to(directory)): sha(p)
            for p in sorted(directory.rglob('*')) if p.is_file() and p.name != 'execution.json'}
        save(directory / 'execution.json', receipt)

    def finish(self):
        require(not self.finished, 'Oracle already sealed')
        require(self.unchanged() and not self.failed, 'Run failed or source changed')
        receipt = dict(schema='release-witness-execution-v1', status='complete',
            plan_sha256=replay.PLAN_SHA256, image=self.runtime['Id'], network='none', mode=self.runtime['mode'],
            request_count=self.request_count, execution_count=self.execution_count, cache_hits=self.cache_hits,
            elapsed_s=time.monotonic() - self.started, source_unchanged=True, snapshot_unchanged=True,
            source_manifest_sha256=sha(self.output / 'source-manifest.json'),
            runtime_sha256=sha(self.output / 'runtime.json'), requests_sha256=sha(self.output / 'requests.jsonl'),
            cases={p.parent.name: sha(p) for p in sorted((self.output / 'cases').glob('*/execution.json'))})
        save(self.output / 'execution.json', receipt)
        self.finished = True
        self.status('complete', source_unchanged=True, snapshot_unchanged=True)
        return receipt


def run_algorithm(output, runtime, plan, algorithm):
    started = time.monotonic()
    oracle = ContainerOracle(output / algorithm, runtime)
    result = reduce_history(oracle, plan['seed'], algorithm, plan['budget']['maximum_uncached_replays_per_algorithm'])
    summary = dict(initial_size=size(plan['seed']), final_size=size(result['final_actions']),
        total_replays=oracle.execution_count, total_requests=oracle.request_count,
        total_cache_hits=oracle.cache_hits, wall_seconds=time.monotonic() - started)
    for purpose, ids in result['request_ids_by_purpose'].items():
        requests = [r for r in oracle.requests if r['call_id'] in ids]
        summary[purpose + '_replays'] = sum(not r['cache_hit'] for r in requests)
        summary[purpose + '_cache_hits'] = sum(r['cache_hit'] for r in requests)
        summary[purpose + '_seconds'] = sum(r['elapsed_s'] for r in requests)
    oracle.finish()
    result.update(schema='witness-reduction-result-v1', algorithm=algorithm, plan_sha256=replay.PLAN_SHA256,
                  summary=summary, source_unchanged=True)
    save(oracle.output / 'result.json', result)
    save(oracle.output / 'witness.json', result['final_actions'])
    print(json.dumps(dict(algorithm=algorithm, **summary)), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--worker', choices=('materialize', 'classify'))
    parser.add_argument('--case', type=Path)
    parser.add_argument('--variant', choices=tuple(replay.PROGRAMS), default='original')
    args = parser.parse_args()
    if args.worker:
        require(args.case is not None and args.output is None, 'Worker requires only --case')
        directory = args.case.resolve(strict=True)
        if args.worker == 'materialize':
            replay._materialize(directory, args.variant)
            bench = directory / 'bench.v'
            # The public-loader body is unchanged; direct vvp runs with this case as cwd.
            bench.write_text(bench.read_text().replace('"/work/programs/', '"programs/')
                             .replace('"/work/raw/', '"raw/'))
        else:
            replay._classify(directory)
        return 0
    require(args.output is not None and args.case is None, 'A release replay requires --output')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    runtime = prepare_runtime(output)
    plan = read(ROOT / HERE / 'plan.json')
    require(sha(ROOT / HERE / 'plan.json') == replay.PLAN_SHA256, 'Frozen reduction plan changed')
    for algorithm in ALGORITHMS:
        run_algorithm(output, runtime, plan, algorithm)
    from experiments.witness_reduction.reviewer_audit import build_report, audit_release
    from experiments.witness_reduction.viewer import render
    provisional = build_report(output)
    (output / 'index.html').write_text(render(provisional))
    save(output / 'report.json', build_report(output))
    audit_release(output)
    print('Completed witness reduction: ' + str(output / 'report.json'), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
