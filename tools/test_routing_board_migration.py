#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Copied-packet corruption controls; original migration evidence stays intact."""
import argparse
import copy
import hashlib
import io
import json
from pathlib import Path
import shutil
import tarfile
import tempfile
from tools.check_routing_board_migration import ROOT, check


def controls(packet):
    original=json.loads((packet/'manifest.json').read_text());results=[]
    for mutation in ('source_identity','archive_identity','coherent_route_readback'):
        with tempfile.TemporaryDirectory(prefix='routing-packet-control-') as temporary:
            dest=Path(temporary);manifest=copy.deepcopy(original)
            for name in manifest.get('prior_attempts',{}):
                target=dest/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(packet/name,target)
            if mutation=='source_identity':manifest['current_sources']['src/flex_loader.v']='0'*64
            elif mutation=='archive_identity':manifest['archive']['sha256']='0'*64
            else:
                target='linux/old-late/wire/observations.json'
                archive=dest/manifest['archive']['path']
                with tarfile.open(packet/manifest['archive']['path'],'r:xz') as source,tarfile.open(archive,'w:xz',preset=1) as altered:
                    for member in source.getmembers():
                        content=source.extractfile(member).read()
                        if member.name==target:
                            data=json.loads(content)
                            rows=[r for r in data['pin_rows'] if r['rst_n'] and r['ui_in']>>4==2 and r['ui_in']>>1&3==3]
                            assert rows
                            for row in rows:row['uo_out']^=2
                            content=(json.dumps(data,indent=2)+'\n').encode()
                            member.size=len(content)
                            manifest['members'][target]=hashlib.sha256(content).hexdigest()
                        altered.addfile(member,io.BytesIO(content))
                manifest['archive']['sha256']=hashlib.sha256(archive.read_bytes()).hexdigest()
            if mutation!='coherent_route_readback':shutil.copyfile(packet/manifest['archive']['path'],dest/manifest['archive']['path'])
            (dest/'manifest.json').write_text(json.dumps(manifest))
            try:check(dest)
            except ValueError as error:results.append(dict(control=mutation,rejected=True,reason=str(error)))
            else:raise AssertionError('altered packet accepted: '+mutation)
    return dict(status='passed',copied_evidence_only=True,controls=results)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--packet',type=Path,default=ROOT/'results/pin_routing_board_migration');p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    result=controls(a.packet)
    with a.output.open('x') as stream:json.dump(result,stream,indent=2);stream.write('\n')
    print(json.dumps(result))
