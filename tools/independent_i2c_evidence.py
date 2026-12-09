#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Retain decoder observations; restore and compare them without rerunning sigrok."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from experiments.independent_i2c_decoder.run import cases, projection, project_events, external_events, differences, changed_bit, vcd, PERIOD_PS


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(value,message):
    if not value:
        raise ValueError(message)


def encoded(value):
    return (json.dumps(value,indent=2,sort_keys=True)+'\n').encode()


def export(run,archive,summary):
    require(not archive.exists() and not summary.exists(),'refusing to replace evidence')
    selected={p.relative_to(run).as_posix():p.read_bytes() for p in sorted(run.rglob('*')) if p.is_file()}
    for name in ('run.py','reproduce.py','test_run.py','plan.json','Dockerfile'):
        selected['sources/'+name]=(ROOT/'experiments/independent_i2c_decoder'/name).read_bytes()
    selected['sources/independent_i2c_evidence.py']=Path(__file__).read_bytes()
    record=json.loads(selected['summary.json'])
    manifest={name:dict(bytes=len(data),sha256=sha(data)) for name,data in selected.items()}
    archive.parent.mkdir(parents=True,exist_ok=True)
    with tarfile.open(archive,'w:gz') as tar:
        for name,data in [('manifest.json',encoded(manifest)),*selected.items()]:
            info=tarfile.TarInfo(name);info.size=len(data);info.mtime=0;info.mode=0o644
            tar.addfile(info,io.BytesIO(data))
    record['evidence']=dict(archive=archive.name,bytes=archive.stat().st_size,sha256=sha(archive.read_bytes()),files=len(manifest))
    summary.write_bytes(encoded(record))
    return dict(status='exported',files=len(manifest),archive_bytes=archive.stat().st_size)


def verify(summary):
    record=json.loads(summary.read_text());evidence=record['evidence'];archive=summary.parent/evidence['archive']
    require(Path(evidence['archive']).name==evidence['archive'],'unsafe archive path')
    require(archive.stat().st_size==evidence['bytes'] and sha(archive.read_bytes())==evidence['sha256'],'archive changed')
    with tarfile.open(archive) as tar:
        members=tar.getmembers();require(all(m.isfile() for m in members),'non-file member')
        require(len(members)==len({m.name for m in members}),'duplicate member')
        data={m.name:tar.extractfile(m).read() for m in members}
    manifest=json.loads(data.pop('manifest.json'))
    require(set(manifest)==set(data) and len(data)==evidence['files'],'inventory differs')
    for name,want in manifest.items():
        require(len(data[name])==want['bytes'] and sha(data[name])==want['sha256'],'member changed: '+name)
    require(json.loads(data['summary.json'])=={k:v for k,v in record.items() if k!='evidence'},'summary differs')
    frozen=json.loads(data['pre-execution.json'])['source_sha256']
    for name,digest in frozen.items():
        require(sha((ROOT/name).read_bytes())==digest,'executed converter/observer source differs: '+name)
    for name,digest in record['archives'].items():
        require(sha((ROOT/'results'/name).read_bytes())==digest,'raw source archive changed')
    corpus={case['id']:case for case in cases()}
    require(set(corpus)=={r['id'] for r in record['results']},'trace selection changed')
    events=0
    for result in record['results']:
        case=corpus[result['id']];prefix='cases/'+case['id']+'/'
        expected,frames=project_events(case)
        actual=external_events(data[prefix+'sigrok.txt'].decode())
        comparison=dict(expected=expected,actual=actual,differences=differences(expected,actual))
        require(json.loads(data[prefix+'comparison.json'])==comparison,'comparison changed')
        points=projection(case['rows'],case['mapping'])
        converted=vcd(points,case['rows'][-1]['t_ps']+PERIOD_PS).encode()
        require(converted==data[prefix+'public-pins.vcd'],'VCD does not reproduce raw public pins')
        require(not comparison['differences'] and result['agreed'],'unexplained decoder disagreement')
        require(case['raw_sha256']==result['raw_sha256'] and sha(converted)==result['vcd_sha256'],'source/VCD identity differs')
        require(sha(data[prefix+'sigrok.txt'])==result['sigrok_sha256'],'decoder output differs')
        require(len(expected)==result['events'] and len(frames)==result['frames'],'event counts differ')
        events+=len(expected)
    control_case=next(case for name,case in corpus.items() if name.startswith('original-good-lifetime-full_target'))
    baseline,control_frames=project_events(control_case)
    points=projection(control_case['rows'],control_case['mapping'])
    end=control_case['rows'][-1]['t_ps']+PERIOD_PS
    pulses=control_frames[0]['pulses']
    control_inputs={}
    for name,index in (('data-bit',9),('ack-bit',8)):
        pulse=pulses[index]
        control_inputs[name]=vcd(changed_bit(points,pulse['rise_ps'],pulse['fall_ps']),end).encode()
    cutoff=pulses[12]['rise_ps']+PERIOD_PS
    control_inputs['truncated']=vcd([p for p in points if p[0]<cutoff],cutoff).encode()
    require(len(record['controls'])==3 and {c['id'] for c in record['controls']}=={'data-bit','ack-bit','truncated'},'control inventory differs')
    for control in record['controls']:
        prefix='controls/'+control['id']+'/'
        observed=json.loads(data[prefix+'comparison.json'])
        require(observed['expected']==baseline,'control reference differs from original observation')
        require(data[prefix+'public-pins.vcd']==control_inputs[control['id']],'control input does not reproduce intended mutation')
        actual=external_events(data[prefix+'sigrok.txt'].decode())
        require(actual==observed['actual'],'control parser differs')
        delta=differences(observed['expected'],actual)
        require(bool(delta) and delta==observed['differences'] and len(delta)==control['differences'] and control['detected'] is True,'control was not detected')
    require(record['cases']==record['matched']==len(corpus) and record['events']==events,'summary counts differ')
    return dict(schema='independent-i2c-decoder-restoration-v1',status='passed',verified_files=len(data),
                traces=len(corpus),events=events,controls=3,decoder_rerun=False,
                archive_sha256=evidence['sha256'],summary_sha256=sha(summary.read_bytes()))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('export','verify'))
    parser.add_argument('--run',type=Path)
    parser.add_argument('--archive',type=Path,default=ROOT/'results/independent_i2c_evidence.tar.gz')
    parser.add_argument('--summary',type=Path,default=ROOT/'results/independent_i2c_review.json')
    parser.add_argument('--receipt',type=Path)
    args=parser.parse_args()
    result=export(args.run,args.archive,args.summary) if args.mode=='export' else verify(args.summary)
    if args.receipt:
        args.receipt.write_bytes(encoded(result))
    print(json.dumps(result))


if __name__=='__main__':
    main()
