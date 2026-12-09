# SPDX-License-Identifier: Apache-2.0
"""Alter copies of recorded evidence; retained results are never modified."""
import argparse
import copy
import json
from pathlib import Path
from audit import audit, observe


def main():
    p=argparse.ArgumentParser();p.add_argument('directory',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    audit(a.directory)
    case=a.directory/'complete_fix-late'
    obs=json.loads((case/'wire/observations.json').read_text()); console=(case/'console.log').read_text()
    checks=[]
    def reject(name, altered, log):
        try: observe(altered,log,'complete_fix')
        except (ValueError,KeyError) as e: checks.append(dict(control=name,rejected=True,reason=str(e)))
        else: raise AssertionError('accepted '+name)
    baseline=a.directory.parent/'linux-integration-01/matrix-01/complete_fix-late'
    reject('all-input historical profile is not the physical profile', json.loads((baseline/'wire/observations.json').read_text()), (baseline/'console.log').read_text())
    changed=copy.deepcopy(obs); changed['guest_summary']['notifications']=0
    reject('notification count altered', changed, console)
    changed=copy.deepcopy(obs)
    next(r for r in changed['pin_rows'] if r['gpa0'])['uio_out']^=0x40
    reject('stimulus not from ASIC output',changed,console)
    changed=copy.deepcopy(obs);changed['program_words'][0]^=1
    reject('firmware metadata differs from actual loader',changed,console)
    reject('missing complete Linux shutdown',obs,console.replace('LI_COMPLETE','MISSING'))
    a.output.write_text(json.dumps(dict(status='passed',controls=checks),indent=2)+'\n')
    print(json.dumps(checks))

if __name__=='__main__': main()
