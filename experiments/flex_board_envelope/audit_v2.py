#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reviewed auditor supplement; preserves the original execution-time observer.

Adds exact matrix identity, input/command binding and common-epoch comparison.
The simulation inputs and electrical acceptance limits are unchanged.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiments.flex_board_envelope import audit as original
read,sha,require,save=original.read,original.sha,original.require,original.save
PINNED={
 'src/flex_core.v':'8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4',
 'src/flex_loader.v':'0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325',
 'src/flex_top.v':'6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46'}


def provenance(output):
    source=output/'source';manifest=read(output/'source-manifest.json')
    own='experiments/flex_board_envelope/audit_v2.py'
    if own in manifest:require(sha(__file__)==manifest[own],'reviewed auditor differs from execution snapshot')
    for name,digest in PINNED.items():require(manifest[name]==digest,'not frozen flex-v3: '+name)
    needed=['experiments/board_envelope/audit_v2.py','experiments/robust_trigger/audit.py',
        'experiments/asic_board_loader/flex_audit.py','experiments/spi_recovery/audit.py',
        'experiments/flex_board_envelope/audit.py','experiments/flex_board_envelope/run.py']
    require(all(name in manifest and sha(ROOT/name)==manifest[name] for name in needed),'observer/runner dependency changed')
    binding=read(output/'physical-binding.json')
    qualification=read(source/'results/pin_routing_evidence/physical_qualification.json')
    netlist=output/'physical/tt_um_stephen_ebert_flex.nl.v'
    require(sha(netlist)==binding['netlist_sha256']==qualification['exports']['nl']['sha256'],'qualified netlist differs')
    models={str(path.relative_to(output/'physical/pdk')):sha(path) for path in (output/'physical/pdk').rglob('*.v')}
    expected={}
    preflight=read(source/'results/pin_routing_release_evidence/physical/preflight.json')
    for name,digest in preflight['resolved_file_sha256'].items():
        if name.startswith('/assets/pdk/') and '/verilog/' in name:expected[name[len('/assets/pdk/'):]]=digest
    routed=read(source/'results/pin_routing_evidence/routed.json')
    for name,digest in routed['source_hashes'].items():
        if '/pdk/' in name and '/verilog/' in name:
            relative=name.split('/pdk/',1)[1]
            require(relative not in expected or expected[relative]==digest,'conflicting cell model manifest')
            expected[relative]=digest
    require(models==binding['cell_model_sha256']==expected and models,'qualified model set differs')
    programs=read(output/'programs.json')
    trigger_digest=hashlib.sha256(b''.join(word.to_bytes(2,'big') for word in programs['trigger'])).hexdigest()
    require(trigger_digest=='fee215578348fae1cc5ee0c1db98191991fe86dcd283ac923ccabd2405106e04','trigger program changed')
    require(hashlib.sha256(b''.join(word.to_bytes(2,'big') for word in programs['uart'])).hexdigest()=='2ef0bfa29ae9a146978dbd7050535865dfa78ed318686696ee25c53dc3cd4bbe','UART repeat program changed')
    for name,words in programs.items():
        require((output/(name+'.hex')).read_text()==''.join(f'{word:04x}\n' for word in words),'HEX image differs')
    plan=read(source/'experiments/flex_board_envelope/plan.json')
    require(plan['implementations']==['rtl','routed'] and plan['routing']=={'0':{'trigger':[2,0,5,3],'uart_pin':1},'1':{'trigger':[6,4,1,7],'uart_pin':3}},'implementation/routing plan changed')
    require([p['expected_electrical_pass'] for p in plan['profiles']]==[True,True,False],'negative control expectation changed')
    compilations=read(output/'compilations.json')
    require(len(compilations)==6,'compile inventory differs')
    binaries={};compile_keys=set()
    for record in compilations:
        key=(record['profile'],record['implementation']);compile_keys.add(key)
        command=record['command'];folder=output/(key[0]+'-'+key[1]);bench=folder/'bench.v'
        require(record['returncode']==0 and record['log_sha256']==sha(folder/'compile.log') and record['bench_sha256']==sha(bench),'compile receipt differs')
        command_root=Path(command[command.index('-o')+1]).parent.parent
        binaries[key]=str(command_root/folder.name/'simulation.vvp')
        files=([str(command_root/'source'/name) for name in PINNED] if key[1]=='rtl' else
               [*[str(command_root/'physical/pdk'/name) for name in sorted(models)],str(command_root/'physical'/netlist.name)])
        flags=[] if key[1]=='rtl' else ['-DFUNCTIONAL','-DSIM']
        require(command==[command[0],'-g2012',*flags,'-s','flex_board_tb','-o',binaries[key],str(command_root/folder.name/'bench.v'),*files],'compiled file set/flags differ')
        require(not re.search(r'\bdut\.',bench.read_text()),'private DUT state access')
        if (folder/'simulation.vvp').exists():require(sha(folder/'simulation.vvp')==record['binary_sha256'],'compiled binary changed')
    require(compile_keys=={(p['id'],k) for p in plan['profiles'] for k in plan['implementations']},'compile matrix differs')
    specs=read(output/'stimuli.json')
    for spec in specs:
        previous=0;lines=[]
        for t,value in spec['events'][1:]:lines.append(f'{t-previous} {value}\n');previous=t
        lines.append(f'{spec["duration_ps"]-previous} 3\n')
        require((output/(spec['id']+'.dat')).read_text()==''.join(lines),'stimulus file changed')
    receipts=read(output/'executions.json')
    for record in receipts:
        folder=output/record['directory'];case=read(folder/'case.json')
        key=(case['profile'],case['implementation']);command=record['command']
        command_root=Path(binaries[key]).parent.parent
        require(command==[command[0],binaries[key],'+OUT='+str(command_root/record['directory']),
            '+STIMULUS='+str(command_root/(case['stimulus']+'.dat')),
            '+ENGINE='+str(case['engine']),'+ALONE='+str(int(case['alone']))],'executed command differs')
        require((folder/'simulation.log').read_text().splitlines().count('COMPLETE')==1,'simulation completion marker absent')
    return dict(frozen_rtl=PINNED,netlist_sha256=binding['netlist_sha256'],model_files=len(models),compile_receipts=len(compilations),execution_receipts=len(receipts))


CASE_AUDIT=original.audit_case
def audit_case(folder,spec,profile,plan,programs):
    case=read(folder/'case.json')
    match=re.fullmatch(r'e([01])-(target|short_then_target)-p(0|25000|37500)(-alone)?',folder.name)
    require(match is not None,'unrecognized case folder')
    engine=int(match[1]);alone=bool(match[4]);kind=folder.parent.name.removeprefix(profile['id']+'-')
    require(kind in ('rtl','routed') and case==dict(profile=profile['id'],implementation=kind,engine=engine,alone=alone,stimulus=spec['id']),'case labels differ from exact matrix')
    result,rows=CASE_AUDIT(folder,spec,profile,plan,programs)
    meta=read(folder/'observed.json');epoch=meta['bus_epoch_ps']
    allowed=(1<<(1 if engine==0 else 3))|(0 if alone else 1<<(5 if engine==0 else 1))
    for row in rows:
        require(row['uio_oe']&~allowed==0,'unintended drive before or during execution')
        if not row['rst_n']:require(row['uio_oe']==0,'output enabled during reset')
    settled=[r for r in rows if r['t_ps']>=epoch]
    require(len({r['ui_in'] for r in settled})==1,'host UI changed during bus replay')
    starts=[];pending={}
    for before,row in zip(rows,rows[1:]):
        if not row['rst_n'] or not before['rst_n']:pending.clear();continue
        if not (before['uo_out']^row['uo_out'])&1:continue
        ui=row['ui_in'];e=ui>>3&1;t=ui>>1&3;n=ui>>4
        if t==0:pending[e]=[n,None]
        elif t==1:pending[e][1]=n
        elif t==2:
            lo,hi=pending.pop(e)
            if n==3 and lo|(hi<<4)==1 and e==1-engine:starts.append(row['t_ps'])
    require(len(starts)==1,'missing/duplicate peer START')
    result['uart_epochs']=dict(origin_ps=meta['origin_ps'],bus_epoch_ps=epoch,trace_end_ps=meta['trace_end_ps'],start_ack_ps=starts[0])
    return result,rows


def audit(output):
    output=Path(output);binding=provenance(output)
    original.audit_case=audit_case
    try:result=original.audit(output)
    finally:original.audit_case=CASE_AUDIT
    by_name={r['directory']:r for r in result['results']}
    for comparison in result['uart_reference_comparisons']:
        left=by_name[comparison['main']]['uart_epochs'];right=by_name[comparison['reference']]['uart_epochs']
        same=left==right;comparison['exact_origin_start_and_end']=same
        if not same:result['failures'].append(dict(directory=comparison['main'],error='UART reference epoch mismatch'))
    result['passed']=not result['failures'] and len(result['results'])==144
    result.update(schema='flex-board-envelope-audit-v2',provenance=binding,
        auditor_sha256=sha(__file__),original_auditor_sha256=sha(ROOT/'experiments/flex_board_envelope/audit.py'))
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('output',type=Path);args=parser.parse_args()
    result=audit(args.output);save(args.output/'audit-v2.json',result)
    print(json.dumps({k:v for k,v in result.items() if k not in ['results','rtl_routed_comparisons','uart_reference_comparisons']},indent=2))
    raise SystemExit(0 if result['passed'] else 1)
