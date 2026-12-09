# SPDX-License-Identifier: Apache-2.0
"""Copied-evidence controls preserve the original simulator result."""
import argparse,copy,json,shutil,tempfile
from pathlib import Path
from experiments.asic_board_loader.audit import audit

def run(original):
    assert audit(original)['status']=='passed'
    profile=json.loads((original/'result.json').read_text()).get('hardware_profile','legacy-v1')
    engine=json.loads((original/'result.json').read_text()).get('engine',0)
    event_mask=(1<<(5 if engine==0 else 1)) if profile=='flex-v3' else (4<<(engine*4) if profile=='flex-v2' else 64)
    checks=[]
    kinds=('wrong_pico_drive','false_output_checkpoint','removed_ack_transition','changed_source')
    if profile=='flex-v3':kinds+=('changed_route_readback',)
    for kind in kinds:
        with tempfile.TemporaryDirectory() as temporary:
            case=Path(temporary)/'copy';shutil.copytree(original,case)
            if kind=='changed_source':
                path=case/'source/demo/asic-bringup/loader.py';path.write_text(path.read_text()+'\n# changed\n')
            elif kind=='false_output_checkpoint':
                path=case/'result.json';obj=json.loads(path.read_text());next(r for r in obj['report'] if r['name']==('128_words_high_pc_output_high' if profile!='legacy-v1' else '64_words_output_high'))['pins']['uio_out']^=event_mask;path.write_text(json.dumps(obj))
            else:
                path=case/'pins.json';obj=json.loads(path.read_text())
                if kind=='wrong_pico_drive':obj[20]['pico_oe']=255
                elif kind=='changed_route_readback':
                    row=next(row for before,row in zip(obj,obj[1:]) if before['rst_n'] and row['rst_n']
                             and (before['uo_out']^row['uo_out'])&1 and (row['ui_in']>>1)&3==3
                             and row['ui_in']>>4 in range(2,6))
                    row['uo_out']^=2
                else:
                    # Hide every post-reset ACK edge; the loaded images cannot reconstruct.
                    for row in obj:
                        if profile!='legacy-v1':row['uo_out'] &= ~1
                        else:row['uio_out'] &= ~8
                path.write_text(json.dumps(obj))
            try:audit(case)
            except (AssertionError,KeyError,ValueError):checks.append(dict(control=kind,rejected=True))
            else:raise AssertionError('corrupted evidence accepted: '+kind)
    return dict(status='passed',controls=checks)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('directory',type=Path);a=p.parse_args();result=run(a.directory)
    (a.directory/'audit-controls.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
