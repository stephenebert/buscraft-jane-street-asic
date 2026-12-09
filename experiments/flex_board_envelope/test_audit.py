#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Try copied, deliberately damaged public observations against the auditor."""
import argparse
import copy
import csv
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiments.flex_board_envelope.audit_v2 import audit_case,read,sha,save


def run(output):
    output=Path(output)
    plan=read(output/'source/experiments/flex_board_envelope/plan.json')
    specs=read(output/'stimuli.json');programs=read(output/'programs.json')
    baseline=output/'nominal-rtl/e0-target-p0'
    control_root=output/'audit-controls';control_root.mkdir(exist_ok=False)
    result,original=audit_case(baseline,specs[0],plan['profiles'][0],plan,programs)
    epoch=read(baseline/'observed.json')['bus_epoch_ps'];records=[]
    def patch_pin_binding(rows):
        for row in rows:
            external=(255&~5)|(row['sda_asic']<<2)|row['scl_asic']
            row['uio_in']=(row['uio_out']&row['uio_oe'])|(external&~row['uio_oe'])
            row['event']=(row['uio_out']&row['uio_oe'])>>5&1
    def missing_drive(rows):
        for row in rows:
            if row['t_ps']>=epoch:row['uio_oe']&=~32
        patch_pin_binding(rows)
    def extra_shared_drive(rows):
        for row in rows:
            if row['t_ps']>=epoch:row['uio_oe']|=4
        patch_pin_binding(rows)
    def early_shared_drive(rows):
        row=next(r for r in rows if r['stage']==0 and r['rst_n']==1)
        row['uio_oe']|=4;patch_pin_binding(rows)
    def shifted_receiver(rows):
        index=next(i for i in range(1,len(rows)) if rows[i-1]['sda_mcp']!=rows[i]['sda_mcp'])
        rows[index]['sda_mcp']=rows[index-1]['sda_mcp']
    def missing_event(rows):
        for row in rows:row['uio_out']&=~32;row['gpio_recognized']=0
        patch_pin_binding(rows)
    def early_event(rows):
        # Move both core/GPIO transitions coherently to an existing earlier
        # observed time. Reconstruct pin inputs, rather than changing only a
        # convenient event label. The data-window assertion must reject it.
        stamp=next(r['t_ps'] for r in rows if r['t_ps']>epoch+20_000_000)
        recognized=stamp+plan['profiles'][0]['output_ps']+plan['mcp_gpio_delay_ps']
        for t in (recognized,):
            if not any(r['t_ps']==t for r in rows):
                row=copy.deepcopy([r for r in rows if r['t_ps']<t][-1]);row['t_ps']=t;rows.append(row)
        rows.sort(key=lambda r:r['t_ps'])
        for row in rows:
            row['uio_out']=(row['uio_out']&~32)|(32 if row['t_ps']>=stamp else 0)
            row['gpio_recognized']=int(row['t_ps']>=recognized)
        patch_pin_binding(rows)
    def uart_corruption(rows):
        # Invert one decoded data-bit center until the next existing edge.
        frame=result['uart']['frames'][0];stamp=int((frame['start_ns']+6400*1.5)*1000)
        index=max(i for i,r in enumerate(rows) if r['t_ps']<=stamp)
        rows[index]['uio_out']^=2;patch_pin_binding(rows)
    for name,mutator in [('missing_event_drive',missing_drive),('shared_sda_driven',extra_shared_drive),
                          ('early_shared_sda_driven',early_shared_drive),('lost_delayed_receiver_edge',shifted_receiver),('missing_event',missing_event),
                          ('coherent_early_event',early_event),('uart_bit_corruption',uart_corruption)]:
        folder=control_root/name/'nominal-rtl/e0-target-p0';folder.mkdir(parents=True)
        for file in ['case.json','observed.json']:shutil.copyfile(baseline/file,folder/file)
        rows=copy.deepcopy(original);mutator(rows)
        with (folder/'trace.csv').open('w',newline='') as handle:
            writer=csv.DictWriter(handle,fieldnames=list(original[0]));writer.writeheader();writer.writerows(rows)
        rejected=False;reason=None
        try:audit_case(folder,specs[0],plan['profiles'][0],plan,programs)
        except (ValueError,AssertionError,IndexError,KeyError) as error:rejected=True;reason=str(error)
        records.append(dict(control=name,rejected=rejected,reason=reason,trace_sha256=sha(folder/'trace.csv')))
    folder=control_root/'wrong_engine_label'/'nominal-rtl/e0-target-p0';folder.mkdir(parents=True)
    for file in ['case.json','observed.json','trace.csv']:shutil.copyfile(baseline/file,folder/file)
    case=read(folder/'case.json');case['engine']=1;save(folder/'case.json',case)
    rejected=False;reason=None
    try:audit_case(folder,specs[0],plan['profiles'][0],plan,programs)
    except (ValueError,AssertionError,IndexError,KeyError) as error:rejected=True;reason=str(error)
    records.append(dict(control='wrong_engine_label',rejected=rejected,reason=reason))
    overload,_=audit_case(output/'over_capacitance-rtl/e0-target-p0',specs[0],plan['profiles'][2],plan,programs)
    records.append(dict(control='functional_success_cannot_override_rise_time_failure',
                        rejected=overload['functional_passed'] and not overload['electrical_passed'],
                        functional_passed=overload['functional_passed'],electrical_passed=overload['electrical_passed']))
    result=dict(passed=all(r['rejected'] for r in records),controls=records,
                checker_sha256=sha(__file__),auditor_sha256=sha(ROOT/'experiments/flex_board_envelope/audit_v2.py'))
    save(control_root/'results.json',result);print(json.dumps(result,indent=2));return result['passed']


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('output',type=Path);args=parser.parse_args()
    raise SystemExit(0 if run(args.output) else 1)
