#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Independent raw-wire and provenance audit of the repaired routed replay.

Expected outputs use the unchanged recipe-preflight public-wire oracle. This
module does not import the compiler, stimulus generator or simulation runner.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.recipe_preflight.audit import (audit_case, expected_specs,
    ROW_FIELDS, PINNED, BENCH_PREFIX_SHA256, normalize_expected)

PHYSICAL = {
    'netlist.v': '54b9607839f302b6cd075b8f638a54decf3c5d0062532b8bc0339e8d1264ec30',
    'sg13cmos5l_stdcell.v': 'b0adbc84c8f78feb01c3d8d9d55e9818ee6502347d336f3a1f846e6a5d64e0a2',
    'sg13cmos5l_udp.v': '5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055',
    'sg13cmos5l_io.v': '204e15c480c16215bbf3eec9edba94104924a28fb81075ed63041f907c514ff9',
    'physical-audit.json': '511ca7c26e98dac71dc18eeae70a673afbddd6af2cda29a53a8c1dd391f4e60a',
}
COMPILER = {
    'repaired': ('transaction_lifetime', 64, '2871ad9dde2a1f9d5f7771623e27d781a74b24905dd3aa0786b17ae79aeb0dd6'),
    'original_control': ('robust_trigger', 61, '088a76b03b45abb249685d78fde07d0880be8eae28de1f29ee9b70f0b2311cae'),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def physical_binding(directory, source):
    directory, source = Path(directory), Path(source)
    for name, digest in PHYSICAL.items():
        require((directory / name).is_file() and not (directory / name).is_symlink()
                and sha(directory / name) == digest, 'Physical input differs: ' + name)
    require((directory / 'LICENSE-IHP').is_file(), 'Missing IHP model license')
    provenance = read(directory / 'manifest.json')
    require(set(provenance) == set(PHYSICAL) | {'LICENSE-IHP'}, 'Physical provenance inventory differs')
    for name, item in provenance.items():
        require(item['sha256'] == sha(directory/name) and type(item['source']) is str,
                'Physical provenance binding differs: '+name)
    audit = read(directory / 'physical-audit.json')
    require(audit['status'] == 'passed' and audit['clock_period_ns'] == 50
            and audit['pdk_and_flow']['PDK'] == 'ihp-sg13cmos5l', 'Unexpected physical audit')
    products = [p for p in audit['layout_product_comparisons'] if p['kind'] == 'netlist']
    require(len(products) == 1 and products[0]['byte_identical'] is True and
            all(products[0][kind]['sha256'] == PHYSICAL['netlist.v'] for kind in ('flow','submission')),
            'Netlist is not the audited flow/submission circuit')
    require(len(audit['inputs']) == 10, 'Physical input inventory differs')
    for item in audit['inputs']:
        require(sha(source / item['path']) == item['tested_sha256'], 'Source no longer matches physical input: ' + item['path'])
    return dict(netlist_sha256=PHYSICAL['netlist.v'], physical_sha256={**PHYSICAL, 'LICENSE-IHP':sha(directory/'LICENSE-IHP'), 'manifest.json':sha(directory/'manifest.json')},
                inputs=audit['inputs'], clock_period_ns=50, pdk=audit['pdk_and_flow'],
                physical_audit_status='passed', sdf_annotated=False)


def audit(output, require_viewer=True):
    output = Path(output)
    source = output / 'source'
    manifest = read(output / 'source-manifest.json')
    for name, digest in manifest.items():
        require(not Path(name).is_absolute() and '..' not in Path(name).parts, 'Unsafe source path')
        require(sha(source / name) == digest, 'Source snapshot changed: ' + name)
        if name in PINNED:
            require(digest == PINNED[name], 'Pinned source differs: ' + name)
    needed = set(PINNED) | {'experiments/repair_routed/plan.json','experiments/repair_routed/plan-freeze.json',
                         'experiments/recipe_preflight/audit.py','experiments/recipe_preflight/stimulus.py',
                         'experiments/repair_routed/viewer.py','experiments/repair_routed/README.md'}
    require(needed <= set(manifest), 'Missing required source input')
    require(manifest['experiments/recipe_preflight/audit.py'] == sha(ROOT/'experiments/recipe_preflight/audit.py'),
            'Audited oracle differs from executing oracle')
    require(manifest['experiments/repair_routed/audit.py'] == sha(__file__), 'Auditor snapshot differs')
    require(manifest['experiments/repair_routed/viewer.py'] == sha(ROOT/'experiments/repair_routed/viewer.py'), 'Viewer snapshot differs')
    execution_summary=read(output/'execution-summary.json')
    require(execution_summary['source_unchanged'] is True and execution_summary['physical_inputs_unchanged'] is True
            and execution_summary['completed_runs']==['repaired-rtl','repaired-routed','original_control-rtl','original_control-routed'],
            'Incomplete or changed-source execution')
    binding = physical_binding(output / 'physical', source)
    require(read(output / 'physical-binding.json') == binding, 'Physical binding differs')
    plan = read(source / 'experiments/repair_routed/plan.json')
    freeze = read(source / 'experiments/repair_routed/plan-freeze.json')
    require(freeze['before_any_dut_execution'] is True and freeze['plan_sha256'] == sha(source/'experiments/repair_routed/plan.json'),
            'Frozen plan differs')
    require(plan['variants'] == ['repaired','original_control'] and plan['implementations'] == ['rtl','routed']
            and plan['cases_per_variant_implementation'] == 120, 'Changed acceptance inventory')
    recipe = normalize_expected({'address':32,'pointer':14,'data_byte':1,'fall_in_byte':3})
    require(read(output/'recipe.json') == recipe and normalize_expected(plan['recipe']) == recipe,
            'Unexpected recipe')
    wanted = expected_specs()
    stimuli = read(output/'stimuli.json')
    require([s['spec'] for s in stimuli] == wanted, 'Declared stimulus inventory differs')
    rows_by_run, results_by_run, equality = {}, {}, []
    for variant,(module,count,pinned_digest) in COMPILER.items():
        firmware = read(output/f'{variant}-firmware.json')
        words = firmware['words']
        require(len(words)==count and all(type(w) is int and 0<=w<=65535 for w in words), 'Firmware image malformed')
        program = dict(engines=[dict(words=words)],bits_per_word=16)
        digest=hashlib.sha256(json.dumps(program,sort_keys=True).encode()).hexdigest()
        require(digest == firmware['program_sha256'] == pinned_digest, 'Loaded firmware identity differs')
        require(json.loads((output/f'{variant}-compiler.log').read_text()) == words, 'Compiler log differs')
        compiler_command=read(output/f'{variant}-compiler-command.json')
        code=('import json,sys;sys.path.insert(0,sys.argv[1]);'
              f'from experiments.{module}.program import firmware;'
              'print(json.dumps(firmware(json.loads(sys.argv[2])).words))')
        require(len(compiler_command)==7 and compiler_command[1:5]==['-B','-I','-c',code]
                and json.loads(compiler_command[6])==recipe, 'Compiler invocation differs')
        for implementation in ('rtl','routed'):
            key=variant+'-'+implementation
            directory=output/key
            commands=read(directory/'commands.json')
            base = Path(commands[1][1]).parent
            work = base.parent
            require(base.name==key and compiler_command[5]==str(work/'source'), 'Execution source/output binding differs')
            sources = [work/'source/src/project.v',work/'source/src/programmable_output.v'] if implementation=='rtl' else [
                work/'physical'/n for n in ('sg13cmos5l_stdcell.v','sg13cmos5l_udp.v','sg13cmos5l_io.v','netlist.v')]
            flags=[] if implementation=='rtl' else ['-DFUNCTIONAL','-DSIM']
            expected=[['/opt/oss-cad-suite/bin/iverilog','-g2012',*flags,'-s','bench','-o',str(base/'simulation.vvp'),
                       str(base/'bench.v'),*map(str,sources)],['/opt/oss-cad-suite/bin/vvp',str(base/'simulation.vvp')]]
            require(commands==expected, 'Compiled sources differ; routed must exclude behavioral RTL')
            execution=read(directory/'execution.json')
            require(execution['variant']==variant and execution['implementation']==implementation and execution['cases']==120
                    and execution['program_sha256']==digest and len(execution['commands'])==2, 'Incomplete execution')
            for command,receipt,leaf in zip(commands,execution['commands'],('compile.log','simulation.log')):
                require(receipt['command']==command and receipt['returncode']==0 and receipt['log_sha256']==sha(directory/leaf), 'Command receipt differs')
            bench=(directory/'bench.v').read_text()
            boundary='record=0;rst_n=0;ui_in=0;host_bits=0;request_bit=0;stimulus_drive=11;'
            require(hashlib.sha256(bench.split(boundary,1)[0].encode()).hexdigest()==BENCH_PREFIX_SHA256,
                    'Public wrapper/loader changed')
            require(not re.search(r'\bdut\.',bench), 'Bench accesses private circuit state')
            require(re.findall(r'\$readmemh\("([^"\n]+)",memory,0,(\d+)\);',bench)==
                    [(str(base/'programs/user-0.hex'),str(count-1))]*120, 'Candidate not loaded for every case')
            require(bench.count(f'for(i=0;i<{count};i=i+1)begin host(1,memory[i][7:0]);host(2,memory[i][15:8]);end')==120
                    and bench.count('host(3,1);')==120,'Public loader count differs')
            require((directory/'programs/user-0.hex').read_text()==''.join(f'{w:04x}\n' for w in words), 'HEX differs')
            lines=(directory/'simulation.log').read_text().splitlines()
            require(lines.count('MATRIX_COMPLETE')==1 and [line.removeprefix('CASE_COMPLETE ') for line in lines if line.startswith('CASE_COMPLETE ')]
                    ==[s['id'] for s in wanted], 'Incomplete simulation markers')
            require({p.name for p in (directory/'raw').iterdir()} == {s['id']+'.csv' for s in wanted}, 'Raw case inventory differs')
            result, rows_by_run[key] = [], {}
            for spec in wanted:
                path=directory/'raw'/(spec['id']+'.csv')
                rows=[]
                with path.open() as stream:
                    for values in csv.reader(stream):
                        require(len(values)==len(ROW_FIELDS),'Raw field count differs')
                        rows.append(dict(zip(ROW_FIELDS,map(int,values))))
                rows_by_run[key][spec['id']]=rows
                result.append(audit_case(dict(id=spec['id'],spec=spec,rows=rows),recipe))
            results_by_run[key]=result
        for spec in wanted:
            case=spec['id']
            left=output/(variant+'-rtl')/'raw'/(case+'.csv')
            right=output/(variant+'-routed')/'raw'/(case+'.csv')
            equality.append(dict(variant=variant,id=case,parsed_equal=rows_by_run[variant+'-rtl'][case]==rows_by_run[variant+'-routed'][case],
                                 byte_identical=left.read_bytes()==right.read_bytes(),rtl_sha256=sha(left),routed_sha256=sha(right)))
    repaired_ok=all(c['status']=='qualified' for kind in ('rtl','routed') for c in results_by_run['repaired-'+kind])
    control_ok=all(any(c['status']=='rejected' and c['id'].startswith('lifetime-') for c in results_by_run['original_control-'+kind]) for kind in ('rtl','routed'))
    equal_ok=all(x['parsed_equal'] and x['byte_identical'] for x in equality) and all(
        results_by_run[v+'-rtl']==results_by_run[v+'-routed'] for v in COMPILER)
    result=dict(schema='repair-routed-independent-audit-v1',status='passed' if repaired_ok and control_ok and equal_ok else 'failed',
        cases_executed=480,repaired_routed_passed=sum(c['status']=='qualified' for c in results_by_run['repaired-routed']),
        negative_control_rejected=sum(c['status']=='rejected' for c in results_by_run['original_control-routed']),
        rtl_routed_traces_identical=equal_ok, physical_binding=binding, source_sha256=manifest,
        plan_sha256=freeze['plan_sha256'],cases=results_by_run,trace_comparisons=equality,limits=plan['limits'])
    if require_viewer:
        from experiments.repair_routed.viewer import html
        require((output/'index.html').read_text()==html(result), 'Evidence viewer differs from independently audited results')
    result['artifact_sha256']={str(p.relative_to(output)):sha(p) for p in output.rglob('*') if p.is_file()
        and p.name not in ('report.json','independent-audit.json','simulation.vvp') and '__pycache__' not in p.parts}
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    require(not args.output.exists(),'Refusing to overwrite audit output')
    report=audit(args.directory)
    if (args.directory/'report.json').exists():
        require(read(args.directory/'report.json')==report, 'Saved report differs from independent reconstruction')
    args.output.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    print(json.dumps({k:report[k] for k in ('status','cases_executed','repaired_routed_passed','negative_control_rejected')}))
    return 0 if report['status']=='passed' else 1

if __name__=='__main__':
    raise SystemExit(main())
