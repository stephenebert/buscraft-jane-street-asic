#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Separate follow-up; preserves the original formal experiment and archives."""
import argparse
import difflib
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, obj):
    Path(path).write_text(json.dumps(obj, indent=2, sort_keys=True)+'\n')


def change(text, old, new):
    assert text.count(old) == 1, 'Mutation must match one exact design site'
    return text.replace(old, new, 1)


def wave_values(signal):
    data = iter(signal.get('data', []))
    values = []
    previous = None
    for code in signal['wave']:
        if code == '.':
            pass
        elif code in '01':
            previous = int(code)
        elif code == '=':
            raw = next(data)
            previous = int(raw, 2) if raw and set(raw) <= {'0', '1'} else None
        elif code == '4':
            if 'data' in signal:
                next(data)
            previous = None
        else:
            raise ValueError('Unsupported WaveJSON symbol ' + code)
        values.append(previous)
    return values


def inspect_cex(attempt, log, mode, variant):
    path = attempt/'counterexample.json'
    if not path.exists() or not (attempt/'counterexample.vcd').exists():
        return None
    raw = path.read_text()
    normalization = None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # Yosys can emit unescaped Verilog backslashes in WaveJSON names.
        # Retain its exact output; normalize name strings only, never values.
        normalized = re.sub(r'"name":\s*"([^"]*)"',
                            lambda m: '"name": ' + json.dumps(m.group(1)), raw)
        data = json.loads(normalized)
        save(attempt/'counterexample.normalized.json', data)
        normalization = 'Escaped raw backslashes in Yosys signal-name strings; data/wave values unchanged.'
    signals = {v['name']:v for v in data['signal']}
    base_failure = re.search(r'temporal induction proof finished - model found for base case: FAIL!',log)
    if mode == 'induction' and not base_failure:
        return None
    if mode == 'transition' and not re.search(r'\n\s+2\s+\\followup_valid\s+1\s+', log):
        return None
    values = {name: wave_values(signal) for name, signal in signals.items()}
    steps = []
    def paired(names, predicate):
        return [i for i, row in enumerate(zip(*(values[n] for n in names)))
                if all(v is not None for v in row) and predicate(*row)]
    if variant == 'missing_conflict_gate':
        steps = paired(['route_commit','route_conflict'], lambda commit,conflict: bool(commit & conflict))
    elif variant == 'wrong_owner_bank':
        steps = paired(['formal_unique','formal_decode'], lambda unique,decode: unique == decode == 0)
    elif variant == 'resume_without_pause':
        for e in range(2):
            steps += paired([f'engines[{e}].loader.resume_execution',f'engines[{e}].loader.paused'], lambda resume,paused: resume == 1 and paused == 0)
    elif variant == 'write_without_staging':
        for e in range(2):
            steps += paired([f'engines[{e}].loader.'+n for n in ['write_tx','write_pc','write_count','staged_valid']],lambda tx,pc,count,staged: bool(tx or pc or count) and staged == 0)
    elif variant == 'resume_restarts_core':
        steps = paired(['followup_valid','followup_released','running'],lambda valid,released,running: valid == released == running == 1)
    if not steps:
        return None
    return {'mechanism_failure_steps':sorted(set(steps)), 'json_sha256':sha(path),'vcd_sha256':sha(attempt/'counterexample.vcd'),
            'signals':list(signals), 'wavejson_normalization':normalization, 'reachable_base_case':bool(base_failure),
            'monitor_enabled_at_step':2 if mode == 'transition' else None}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[2])
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--yosys',type=Path,required=True)
    args=p.parse_args(); root=args.source.resolve();out=args.output.resolve()
    out.mkdir(parents=True,exist_ok=False)
    files=['src/flex_top.v','src/flex_loader.v','src/flex_core.v','LICENSE','NOTICE']
    for folder in ['formal_ownership','formal_followup']:
        files += [str(f.relative_to(root)) for f in (root/'experiments'/folder).glob('*') if f.is_file()]
    source=out/'source'
    for name in sorted(files):
        dest=source/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(root/name,dest)
    manifest={name:sha(source/name) for name in sorted(files)};save(out/'source-manifest.json',manifest)
    exp=source/'experiments/formal_followup';plan=json.loads((exp/'plan.json').read_text())
    assert sha(exp/'plan.json')==(exp/'plan.sha256').read_text().split()[0]
    for name,digest in plan['original_inputs_sha256'].items():assert manifest[name]==digest,name
    spec=importlib.util.spec_from_file_location('frozen_ownership',source/'experiments/formal_ownership/run.py')
    original=importlib.util.module_from_spec(spec);spec.loader.exec_module(original)
    yosys=args.yosys.resolve();libexec=yosys.parent.parent/'libexec/yosys'
    tool={'path':str(yosys),'sha256':sha(yosys),'version':subprocess.check_output([str(yosys),'-V'],text=True).strip()}
    if libexec.exists():tool['libexec']={'path':str(libexec),'sha256':sha(libexec)}
    save(out/'tool.json',tool)
    result={'schema':'formal-followup-result-v1','status':'running','plan_sha256':sha(exp/'plan.json'),
        'source_manifest_sha256':sha(out/'source-manifest.json'),'tool_sha256':sha(out/'tool.json'),
        'jobs':{},'limits':plan['limits'],'proof_scope':plan['proof_scope']}
    save(out/'result.json',result)
    for group,variants in plan['jobs'].items():
        result['jobs'][group]={}
        for variant in variants:
            mutation=variant!='baseline';model=out/'models'/group/variant;model.mkdir(parents=True)
            if group=='stopped_core_closure':
                design=(source/'src/flex_core.v').read_text();original_design=design
                if mutation:design=change(design,'end else if (start && !running) begin','end else if ((start || resume_execution) && !running) begin')
                props=(exp/'core_closure.vh').read_text();instrumented=design.replace('endmodule',props+'\nendmodule')
                (model/'design.v').write_text(design);(model/'model.v').write_text(instrumented)
                setup=f'read_verilog -formal {model}/model.v\nprep -top flex_core -flatten\nchformal -lower\nmemory_map\nopt\ncheck -assert\n'
                mode='transition'
                invocation='sat -seq 2 -set-init-def -set-def-inputs -prove-asserts -prove-skip 1 '
                invocation+=('-falsify' if mutation else '-verify')+' -show-ports -show followup_valid -show followup_released -show followup_stale_writes -show pc -show shift_register -show loop_counter'
                if mutation:(model/'mutation.diff').write_text(''.join(difflib.unified_diff(original_design.splitlines(True),design.splitlines(True),fromfile='original/flex_core.v',tofile='mutant/flex_core.v')))
            else:
                inherited=variant if group=='ownership_induction' else 'baseline'
                top,loader=original.instrument(source,inherited);original_design=loader
                if group=='loader_gating':
                    if variant=='resume_without_pause':loader=change(loader,'if (!paused || loader_error) error_next = 1\'b1;',"if (loader_error) error_next = 1'b1;")
                    if variant=='write_without_staging':loader=change(loader,'if (!paused || loader_error || !staged_valid ||','if (!paused || loader_error ||')
                    if mutation:(model/'mutation.diff').write_text(''.join(difflib.unified_diff(original_design.splitlines(True),loader.splitlines(True),fromfile='original/flex_loader.v',tofile='mutant/flex_loader.v')))
                    loader=loader.replace('endmodule',(exp/'loader_gating.vh').read_text()+'\nendmodule')
                (model/'flex_top.v').write_text(top);(model/'flex_loader.v').write_text(loader)
                shutil.copy2(source/'experiments/formal_ownership/core_abstract.v',model/'core_abstract.v')
                setup=original.setup_script(model)
                mode='induction'
                invocation='sat -seq 2 -tempinduct -maxsteps 12 -timeout 100 -set-assumes -prove-asserts '
                invocation+=('-falsify' if mutation else '-verify')+' -show-ports -show route_active -show route_owners -show route_commit -show route_conflict -show formal_unique -show formal_decode -show formal_status'
                if group=='loader_gating':invocation+=' -show engines[0].loader.resume_execution -show engines[0].loader.write_tx -show engines[0].loader.write_pc -show engines[0].loader.write_count -show engines[0].loader.staged_valid -show engines[0].loader.paused -show engines[1].loader.resume_execution -show engines[1].loader.write_tx -show engines[1].loader.write_pc -show engines[1].loader.write_count -show engines[1].loader.staged_valid -show engines[1].loader.paused'
            invocation+=' -dump_json counterexample.json -dump_vcd counterexample.vcd\n'
            attempt=out/'jobs'/group/variant
            record,log=original.execute(yosys,attempt,setup+invocation)
            marker=('SAT temporal induction proof finished - model found for base case: FAIL!' if mutation else 'Induction step proven: SUCCESS!') if mode=='induction' else ('SAT proof finished - model found: FAIL!' if mutation else 'SAT proof finished - no model found: SUCCESS!')
            cex=inspect_cex(attempt,log,mode,variant) if mutation else None
            passed=record['exit_code']==0 and not record['warnings'] and marker in log and (not mutation or cex is not None)
            record.update({'status':'passed' if passed else 'failed_or_inconclusive','kind':mode,'variant':variant,
                'expected':'base_case_counterexample' if mutation and mode=='induction' else ('transition_counterexample' if mutation else 'proof'),
                'expected_marker':marker,'counterexample':cex,'base_cases_proven':[int(n) for n in re.findall(r'Base case for induction length (\d+) proven',log)],
                'model_sha256':{f.name:sha(f) for f in model.iterdir() if f.is_file()}})
            save(attempt/'result.json',record);result['jobs'][group][variant]=record;save(out/'result.json',result)
            print(group,variant,record['status'],record['wall_seconds'],flush=True)
    result['status']='passed' if all(v['status']=='passed' for jobs in result['jobs'].values() for v in jobs.values()) else 'failed_or_inconclusive'
    save(out/'result.json',result);print(result['status'],flush=True)
    return 0 if result['status']=='passed' else 1

if __name__=='__main__':raise SystemExit(main())
