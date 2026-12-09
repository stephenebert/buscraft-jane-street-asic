#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Corrupt copies of real captures; keep originals and require rejection."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiments.max31855_clock40.audit import clock_capture, read, sha
from experiments.max31855_clock40.plan import make


def save(path,value):path.write_text(json.dumps(value,indent=2,sort_keys=True)+'\n')


def run(source, output):
    source,output=Path(source),Path(output)
    output.mkdir(parents=True,exist_ok=False)
    manifest=read(source/'source-manifest.json'); results=[]
    for selected in make()['clocks']:
        original=source/selected['clock_profile']/'stream_recovery/wire'
        accepted=clock_capture(original,selected,manifest)
        if not accepted['passed']:raise ValueError('unaltered capture does not pass')
        for name in ('short_prefix','missing_edge','wrong_frequency','crossed_profile','wrong_watchdog','wrong_core','short_tail',
                     'missing_image','reload_wrong_image','changed_final_image','wrong_sensor_count','wrong_uart_count'):
            with tempfile.TemporaryDirectory(prefix='max-clock-controls-',dir=output) as tmp:
                target=Path(tmp)/'wire';shutil.copytree(original,target)
                clock=target/'clock-edges.csv';lines=clock.read_text().splitlines()
                if name=='short_prefix':clock.write_text('\n'.join(lines[:102])+'\n')
                if name=='missing_edge':clock.write_text('\n'.join(lines[:50]+lines[51:])+'\n')
                if name=='wrong_frequency':clock.write_text(lines[0]+'\n'+'\n'.join(str(int(x)*2) for x in lines[1:])+'\n')
                if name=='short_tail':clock.write_text('\n'.join(lines[:-1])+'\n')
                if name=='crossed_profile':
                    p=target/'clock-config.json';value=read(p);value['selected']['clock_profile']='wrong';save(p,value)
                if name=='wrong_core':
                    p=target/'commands.json';value=read(p);value['rtl_hashes'][selected['core']]='0'*64;save(p,value)
                if name=='missing_image':
                    p=target/'images.json';images=read(p);images.pop(next(k for k in images if k!='01941400'));save(p,images)
                if name=='reload_wrong_image':
                    p=target/'reloads.json';rows=read(p);rows[0]['image_sha256']='0'*64;save(p,rows)
                if name=='changed_final_image':
                    p=target/'sensor.hex';rows=p.read_text().splitlines();rows[0]='ffff';p.write_text('\n'.join(rows)+'\n')
                if name in ('wrong_sensor_count','wrong_uart_count'):
                    p=target/'commands.json';value=read(p);value['sensor_words' if name=='wrong_sensor_count' else 'uart_words']-=1;save(p,value)
                if name=='wrong_watchdog':
                    p=target/'images.json';images=read(p)
                    for image in images.values():
                        image['words']=[n^1 if n>>12==14 and n!=0xe000 else n for n in image['words']]
                        image['sha256']=hashlib.sha256(''.join(f'{n:04x}\n' for n in image['words']).encode()).hexdigest()
                    save(p,images)
                result=clock_capture(target,selected,manifest)
                record=dict(clock_profile=selected['clock_profile'],mutation=name,rejected=not result['passed'],errors=result['errors'])
                results.append(record)
                if result['passed']:raise ValueError('corrupted capture accepted: '+name)
    save(output/'report.json',dict(status='passed',cases=results,count=len(results),
        auditor_sha256=sha(Path(__file__).with_name('audit.py')),source_report_sha256=sha(source/'report.json')))
    print(json.dumps(dict(status='passed',rejected=len(results))))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
    a=p.parse_args();run(a.input,a.output)
