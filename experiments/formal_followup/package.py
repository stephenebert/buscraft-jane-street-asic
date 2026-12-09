#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package existing follow-up observations without running a solver."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import tarfile

ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True)+'\n')


def copy_tree(source, dest):
    for path in sorted(source.rglob('*')):
        if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc':
            assert not path.is_symlink()
            target = dest/path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=Path, required=True)
    args = parser.parse_args()
    stage = args.stage.resolve()
    stage.mkdir(parents=True, exist_ok=False)
    runs = {'final': 'formal-followup-04', 'replay': 'formal-followup-05-frozen-replay'}
    for name, directory in runs.items():
        copy_tree(ROOT/'build'/directory, stage/name)
    history = ['formal-followup-01', 'formal-followup-02', 'formal-followup-03']
    for directory in history:
        copy_tree(ROOT/'build'/directory, stage/'history'/directory)
    auditor = ROOT/'experiments/formal_followup'
    copy_tree(auditor, stage/'auditor-source/experiments/formal_followup')
    save(stage/'auditor-source.json', {str(p.relative_to(stage/'auditor-source')):sha(p)
         for p in sorted((stage/'auditor-source').rglob('*')) if p.is_file()})
    for name in ['LICENSE', 'NOTICE']:
        shutil.copy2(ROOT/name, stage/name)
    inventory = {str(p.relative_to(stage)):{'bytes':p.stat().st_size,'sha256':sha(p)}
                 for p in sorted(stage.rglob('*')) if p.is_file()}
    save(stage/'inventory.json', inventory)
    archive = ROOT/'results/formal_followup_evidence.tar.gz'
    with archive.open('wb') as raw, gzip.GzipFile(fileobj=raw, filename='', mode='wb', mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode='w') as bundle:
            for path in sorted(stage.rglob('*')):
                if path.is_file():
                    info=tarfile.TarInfo(str(path.relative_to(stage)))
                    info.size=path.stat().st_size; info.mode=0o644; info.mtime=0
                    with path.open('rb') as contents:
                        bundle.addfile(info, contents)
    result = json.loads((stage/'final/result.json').read_text())
    plan = json.loads((stage/'final/source/experiments/formal_followup/plan.json').read_text())
    summary = {'schema':'formal-followup-evidence-v1','status':'passed',
        'baseline_commit':plan['baseline'],'execution_parent_commit':plan['reviewed_head'],
        'baseline_rtl_sha256':{k:v for k,v in plan['original_inputs_sha256'].items() if k.startswith('src/')},
        'plan_sha256':result['plan_sha256'],'auditor_sha256':sha(auditor/'verify.py'),
        'auditor_source_manifest_sha256':sha(stage/'auditor-source.json'),
        'evidence':{'archive':'results/'+archive.name,'archive_file':archive.name,
            'bytes':archive.stat().st_size,'sha256':sha(archive),'files':len(inventory),
            'inventory_sha256':sha(stage/'inventory.json')},
        'checks':{'unbounded_inductive_proofs':2,'universal_transition_proofs':1,
            'induction_base_case_counterexamples':4,'transition_counterexamples':1},
        'runs':{name:{'original_directory':directory,'result_sha256':sha(stage/name/'result.json'),
            'source_manifest_sha256':sha(stage/name/'source-manifest.json')} for name,directory in runs.items()},
        'history':history,
        'limits':[
            'Original ownership induction settings and assertion set, actual top/loaders with unconstrained core outputs and initial sampled reset only.',
            'Loader and stopped-core results compose with previously archived STOP/expiry entry proofs; no full loader/core/firmware induction claim.',
            'Fresh START can restart. An obsolete command during a later newly started PAUSE is not covered.',
            'Raw malformed Yosys WaveJSON name escapes are preserved beside name-only normalized copies; waveform data are unchanged.',
            'Attempt01 ended at a parser exception, with partial result still marked running; its raw saved solver observations are retained, not counted as a completed experiment.',
            'Attempt02 produced a stopped-core mutation example with nonzero directions; attempt03 scoped that assertion to released states and added mechanism audits. Neither diagnostic replaces the final04 run.',
            'Auditor and packaging documentation were added after final solver execution and are separately source-bound.',
            'Installed tool binaries are not bundled; their identities are recorded. No new physical, analog, CDC, timing or silicon qualification.',
            'Restoration checks hashes, model derivations and saved outcomes without executing a solver or simulator.'
        ]}
    save(ROOT/'results/formal_followup.json',summary)
    print(json.dumps(summary,indent=2))


if __name__=='__main__':
    main()
