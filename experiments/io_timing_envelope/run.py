#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run a frozen, bounded load/input-transition study of the retained routed block."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid

from derive import derive, sha

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SCRIPTS = '/nix/store/9k9an9gig3wy8psajmpm2c6pzl9qkiv1-python3-3.13.13-env/lib/python3.13/site-packages/librelane/scripts'
DRIVING = '''set_driving_cell \\
    -lib_cell [lindex [split $::env(SYNTH_DRIVING_CELL) "/"] 0] \\
    -pin [lindex [split $::env(SYNTH_DRIVING_CELL) "/"] 1] \\
    $all_inputs_wo_clk_rst'''


def check(value, message):
    if not value:
        raise ValueError(message)


def save(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True)+'\n')


def main():
    check(not os.environ.get('PYTHONOPTIMIZE') and __debug__, 'Optimization forbidden while restoring original reference evidence')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    a=p.parse_args()
    plan=json.loads((HERE/'plan.json').read_text())
    check(sha(HERE/'plan.json') == (HERE/'plan.sha256').read_text().strip(), 'Frozen plan changed')
    check(sha(HERE/'library-bounds.json') == plan['library_bounds_sha256'], 'Frozen library bounds changed')
    out=a.output.resolve();out.mkdir(parents=True, exist_ok=False)
    sources={}
    for file in [ROOT/'LICENSE', ROOT/'NOTICE', ROOT/'results/clock_envelope.json', ROOT/'experiments/clock_envelope/restore.py', *sorted(HERE.glob('*'))]:
        if file.is_file():
            rel=file.relative_to(ROOT).as_posix();dest=out/'source'/rel;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(file,dest);sources[rel]=sha(dest)
    save(out/'source-manifest.json',sources)
    restore=[sys.executable,'-B',str(ROOT/'experiments/clock_envelope/restore.py'),'--output',str(out/'reference-restoration')]
    save(out/'reference-restore-command.json',restore)
    proc=subprocess.run(restore,capture_output=True,text=True,timeout=120)
    (out/'reference-restore.log').write_text(proc.stdout+proc.stderr)
    check(proc.returncode==0,'Original reference did not restore; retained log')
    ref=out/'reference-restoration/evidence';inp=ref/'input'
    for name,digest in plan['input_hashes'].items():check(sha(inp/name)==digest,'Reference input changed: '+name)
    check(derive(ref)==json.loads((HERE/'library-bounds.json').read_text()),'Endpoint library derivation differs')
    docker=['docker','run','--rm','--pull','never','--network','none','--cpus','4','--memory','6g',
            '--mount',f'type=bind,source={out},target=/work',
            '--mount',f'type=bind,source={inp},target=/input,readonly',
            '--workdir','/work','--entrypoint','python3',plan['image']]
    inspect='''import hashlib,json,pathlib,shutil,subprocess
p=pathlib.Path("'''+SCRIPTS+'''")
r={}
for n in ['base.sdc','openroad/sta/corner.tcl','openroad/common/io.tcl','openroad/common/set_global_connections.tcl']:
 r[n]=hashlib.sha256((p/n).read_bytes()).hexdigest()
s=pathlib.Path(shutil.which('sta'));t=s.resolve()
r['sta']={'path':str(s),'real_path':str(t),'sha256':hashlib.sha256(t.read_bytes()).hexdigest(),'version':subprocess.check_output(['sta','-version'],text=True).strip()}
print(json.dumps(r,sort_keys=True))
'''
    proc=subprocess.run(docker+['-c',inspect],capture_output=True,text=True,timeout=60)
    (out/'runtime-inspection.log').write_text(proc.stdout+proc.stderr)
    check(proc.returncode==0,'Runtime inspection failed')
    runtime=json.loads(proc.stdout)
    check(runtime==json.loads((ref/'runtime/identity.json').read_text()),'Pinned runtime changed')
    save(out/'runtime.json',runtime)
    bounds=json.loads((HERE/'library-bounds.json').read_text())
    inputs=bounds['endpoints']['inputs'];outputs=bounds['endpoints']['outputs']
    # Report every affected port, first input receiver, and output driver input.
    pins=set(inputs)|set(outputs)|{'clk'}
    typical=next(iter(bounds['libraries'].values()))['cells']
    for endpoints in inputs.values():
        pins.update(e['instance']+'/'+e['pin'] for e in endpoints)
    for endpoints in outputs.values():
        for e in endpoints:
            pins.add(e['instance']+'/'+e['pin'])
            pins.update(e['instance']+'/'+pin for pin,data in typical[e['cell']].items() if data['direction']=='input')
    jobs=[]
    for case in plan['cases']:
        for corner in plan['corners']:
            folder=out/case['name']/corner;folder.mkdir(parents=True)
            relative=folder.relative_to(out).as_posix();previous=ref/'period-50'/corner
            env=(previous/'env.tcl').read_text()
            env+='\nset ::env(OUTPUT_CAP_LOAD) '+str(case['load_pf']*1000)+'\n'
            if case['input_transition_ns'] is not None:
                base=(ref/'runtime/base.sdc').read_text()
                check(base.count(DRIVING)==1,'Non-clock driving-cell stanza is ambiguous')
                (folder/'base.sdc').write_text(base.replace(DRIVING,'set_input_transition '+str(case['input_transition_ns'])+' $all_inputs_wo_clk_rst'))
                env+=f'set ::env(_SDC_IN) /work/{relative}/base.sdc\n'
            (folder/'env.tcl').write_text(env)
            script=(previous/'run.tcl').read_text().replace('/work/period-50/'+corner+'/', '/work/'+relative+'/')
            script=script.replace('puts "CLOCK_ENVELOPE_COMPLETE"','')
            script+='\nputs "%OL_CREATE_REPORT endpoint-nets.rpt"\n'
            for port in sorted(set(inputs)|set(outputs)|{'clk'}):
                script+=f'puts {{PORT {port}}}\nreport_net -corner {corner} -digits 9 {{{port}}}\n'
            script+='puts "%OL_END_REPORT"\nputs "%OL_CREATE_REPORT endpoint-slews.rpt"\n'
            for pin in sorted(pins):script+=f'sta::report_slews -corner {corner} {{{pin}}}\n'
            script+='puts "%OL_END_REPORT"\nputs "IO_TIMING_ENVELOPE_COMPLETE"\n'
            (folder/'run.tcl').write_text(script)
            invoke="import subprocess,sys;sys.exit(subprocess.call(['sta','-no_splash','-exit',sys.argv[1]]))"
            container_name='flex-io-'+uuid.uuid4().hex
            command=docker[:2]+['--name',container_name]+docker[2:]+['-c',invoke,'/work/'+relative+'/run.tcl'];save(folder/'command.json',command)
            begin=time.monotonic()
            with (folder/'sta.log').open('w') as log:
                try:
                    proc=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=300);code,timeout=proc.returncode,False
                except subprocess.TimeoutExpired:
                    code,timeout=None,True
                    cleanup=subprocess.run(['docker','rm','-f',container_name],capture_output=True,text=True,timeout=30)
                    (folder/'timeout-cleanup.log').write_text(cleanup.stdout+cleanup.stderr)
                    check(cleanup.returncode==0,'Timed-out task container cleanup failed: '+container_name)
            text=(folder/'sta.log').read_text()
            for name,body in re.findall(r'%OL_CREATE_REPORT (\S+)\n(.*?)%OL_END_REPORT',text,re.S):(folder/name).write_text(body)
            metrics={k:float(v) for k,v in re.findall(r'^%OL_METRIC_[FI] (\S+) (\S+)$',text,re.M)}
            warnings=[line for line in text.splitlines() if re.match(r'^(?:Error|Warning|\[ERROR|\[WARNING)',line)]
            result={'case':case['name'],'corner':corner,'returncode':code,'timeout':timeout,'elapsed_seconds':round(time.monotonic()-begin,3),'metrics':metrics,'warnings':warnings,'complete':'IO_TIMING_ENVELOPE_COMPLETE' in text,'log_sha256':sha(folder/'sta.log'),'script_sha256':sha(folder/'run.tcl'),'env_sha256':sha(folder/'env.tcl')}
            save(folder/'result.json',result);jobs.append(result)
            save(out/'result.json',{'status':'in_progress','jobs':jobs})
            print(case['name'],corner,'returncode',code,'complete',result['complete'],'warnings',len(warnings),flush=True)
            if code!=0 or timeout or not result['complete'] or warnings:
                save(out/'result.json',{'status':'execution_failed','jobs':jobs})
                raise SystemExit('Execution failed; all observations retained. No automatic retry.')
    save(out/'result.json',{'schema':'io-timing-envelope-run-v1','status':'executed','jobs':jobs,'plan_sha256':sha(HERE/'plan.json'),'source_manifest_sha256':sha(out/'source-manifest.json'),'runtime_sha256':sha(out/'runtime.json'),'reference_archive_sha256':plan['reference_archive_sha256']})

if __name__=='__main__':main()
