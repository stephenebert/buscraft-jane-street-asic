#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check full clock captures, Linux output and public pins independently.

No firmware generator, bridge implementation or application decoder is imported.
The established stream observer checks literal rows and physical SPI/UART timing.
This observer additionally binds clock cadence, RTL choice and sensor watchdogs.
"""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.application_sensor_paths import audit as stream
from experiments.max31855.audit import Trace, bit, decode_uart
from experiments.max31855_linux.audit import Checks, RTL, REVISION, ARCHIVE
from experiments.max31855_linux import audit as original
from experiments.linux_integration.provenance import cpio_files
from experiments.max31855_clock40.plan import make, CORE, CORE_SHA, SPECIALIZED_SOURCE_SHA

sha, read = stream.sha, stream.read
EXECUTED_AUDITOR_SHA = '4089e0ae3fceab38dc8914e310257e2c6a61a796e1533643a2f08ea090f1c0e3'


def clock_capture(wire, selected, manifest, initial_word='01941400', expected_words=None):
    wire=Path(wire); checks=Checks(); check=checks.check
    trace=Trace(wire/'trace.csv')
    with (wire/'clock-edges.csv').open(newline='') as f:
        rows=csv.DictReader(f)
        if rows.fieldnames != ['time_ps']: raise ValueError('clock CSV columns differ')
        edges=[int(row['time_ps']) for row in rows]
    period=selected['core_period_ns']*1000
    check(bool(edges) and 0 < edges[0] <= period, 'clock_capture_start')
    check(len(edges)>1 and all(b-a==period for a,b in zip(edges,edges[1:])), 'complete_clock_cadence')
    check(bool(edges) and 0 <= trace.times[-1]*1000-edges[-1] <= period, 'clock_capture_end')
    check(trace.times[0]==0, 'trace_origin')
    check(trace.times[-1]==read(wire/'bridge-proof.json')['end_ns']+2,'clock_capture_bound_to_completed_trace')
    expected={n:d for n,d in RTL.items() if n!='src/flex_core.v'}
    expected[selected['core']]=CORE_SHA if selected['core']==CORE else RTL['src/flex_core.v']
    config, commands=read(wire/'clock-config.json'),read(wire/'commands.json')
    check(config['selected']==selected, 'explicit_clock_identity')
    check(config['rtl_hashes']==commands['rtl_hashes']==expected, 'compiled_rtl_selection')
    check(config['retained_bridge_sha256']==sha(wire/'retained_bridge.py')==
          config['base_bridge_sha256']==manifest['experiments/application_sensor_paths/bridge.py'],
          'retained_bridge_source')
    check(config['testbench_sha256']==sha(wire/'bridge_tb.v'), 'derived_testbench_hash')
    command=commands['compile']
    check(len(command)==6+len(expected)+1 and command[1:4]==['-g2012','-s','max31855_linux_bridge_tb'] and
          command[4]=='-o' and Path(command[5]).name=='bridge.vvp', 'compile_command_shape')
    # Sources are explicit final positional arguments, not inferred from a label.
    files=command[6:]
    check(len(files)==len(expected)+1 and Path(files[-1]).name=='bridge_tb.v', 'compile_input_count')
    for name,digest in expected.items():
        matching=[p for p in files[:-1] if p.endswith('/'+name)]
        check(len(matching)==1 and manifest.get(name)==digest, 'compiled_source_identity', path=name)
    check('always #'+f"{selected['core_period_ns']/2:g}"+' clk=~clk;' in (wire/'bridge_tb.v').read_text(),
          'derived_clock_source')
    images=read(wire/'images.json')
    frames,reloads=read(wire/'frames.json'),read(wire/'reloads.json')
    expected_words=expected_words if expected_words is not None else [f['bytes_hex'] for f in frames]
    check(set(images)==set(expected_words)|{initial_word},'complete_sensor_image_inventory')
    check([r['word_hex'] for r in reloads]==expected_words,'complete_reload_image_inventory')
    for word, image in images.items():
        check(len(image['words'])==53 and all(type(n) is int and 0<=n<=65535 for n in image['words']),
              'sensor_word_count_and_width',word=word)
        encoded=''.join(f'{n:04x}\n' for n in image['words']).encode()
        check(hashlib.sha256(encoded).hexdigest()==image['sha256'], 'sensor_image_bytes', word=word)
        limits=[n for n in image['words'] if n>>12==14]
        check(limits==[0xe000,0xe000|selected['sensor_watchdog_units']], 'sensor_limit_operand', word=word)
    for reload in reloads:
        check(reload['image_sha256']==images.get(reload['word_hex'],{}).get('sha256'),
              'reload_image_binding',word=reload['word_hex'])
    last_word=expected_words[-1] if expected_words else initial_word
    check(sha(wire/'sensor.hex')==images.get(last_word,{}).get('sha256'),'final_loaded_image')
    uart_words=(wire/'uart.hex').read_text().splitlines()
    check(commands['sensor_words']==53 and commands['uart_words']==len(uart_words)==20,
          'download_image_lengths')
    check(commands['run'].count('+SENSOR_WORDS=53')==1 and commands['run'].count('+UART_WORDS=20')==1,
          'launched_image_lengths')
    return checks.result(edges=len(edges),period_ps=period,first_edge_ps=edges[0] if edges else None,
        last_edge_ps=edges[-1] if edges else None,trace_end_ns=trace.times[-1],
        clock_csv_sha256=sha(wire/'clock-edges.csv'))


def release_bound(folder, selected):
    wire=Path(folder)/'wire'; trace=Trace(wire/'trace.csv')
    checks=Checks(); check=checks.check; latencies=[]
    for frame in read(wire/'frames.json'):
        start,end=frame['cs_rise_ns'],frame['end_ns']
        deadline=start+16*selected['core_period_ns']+1
        rows=trace.physical_interval(deadline,end)
        check(bool(rows) and all(not bit(r,'oe',5) for r in rows), 'clock_scaled_release_deadline')
        first=next((r['time_ns'] for r in trace.between(start,end) if not bit(r,'oe',5)),None)
        check(first is not None and first-start<=16*selected['core_period_ns']+1,'observed_release')
        latencies.append(None if first is None else first-start)
    return checks.result(release_latencies_ns=latencies)


def watchdog(wire, selected, manifest):
    wire=Path(wire); checks=Checks(); check=checks.check
    timing=clock_capture(wire,selected,manifest)
    check(timing['passed'],'watchdog_clock',details=timing['errors'])
    trace=Trace(wire/'trace.csv'); stall=read(wire/'stall.json')
    start,end=stall['start_ns'],stall['end_ns']
    check(end-start==860000,'declared_stall_duration')
    rises=trace.edges('ext',0)
    check(not [t for t in rises if start<t<=end], 'no_clock_during_stall')
    check(all(bit(r,'ext',7)==0 for r in trace.physical_interval(start,end)), 'selected_stall')
    first=next((r for r in trace.between(start,end) if r['status']&0x80),None)
    elapsed=None if first is None else first['time_ns']-start
    check(elapsed is not None and 819200<=elapsed<=819200+16*selected['core_period_ns']+1,
          'preserved_sensor_watchdog', observed_ns=elapsed)
    if first:
        check(all(not bit(r,'oe',5) for r in trace.between(first['time_ns'],end)), 'fault_releases_so')
    uart=decode_uart(trace,1,end)
    check(uart['passed'],'uart_during_watchdog',details=uart['errors'])
    return checks.result(clock=timing,fault_elapsed_ns=elapsed,uart_frames=uart['frame_count'])


def constant_console(text, profile, plan):
    checks=Checks(); check=checks.check
    result=original.audit_console(text,profile)
    codes=[e['code'] for e in result['errors']]
    check(codes.count('generic_unexpected_output')==3 and codes.count('generic_values')==1 and
          not [code for code in codes if code not in ('generic_unexpected_output','generic_values')],
          'unchanged_constant_acquisition',details=result['errors'])
    rows=re.findall(r'^MX_DISPLAY .*$',text.replace('\r',''),re.M)
    check(rows==[plan['constant_display_rows'][profile]]*3,'constant_display_rows',observed=rows)
    return checks.result(display_rows=rows,spi_reads=8)


def audit(folder, partial=False, reaudit=False):
    folder=Path(folder); checks=Checks(); check=checks.check; cases=[]; stalls=[]
    try:
        plan=make(); report=read(folder/'report.json'); manifest=read(folder/'source-manifest.json')
        check(read(folder/'plan.json')==plan and sha(folder/'plan.json')==report['plan_sha256'],'frozen_plan')
        check(report['schema']=='max31855-clock-migration-run-v1' and
              report['status']=='executed; requires independent clock and application audit' and
              report['source_unchanged'] is True and report['plan_unchanged'] is True,'execution_status')
        for name,digest in manifest.items():check(sha(folder/'source'/name)==digest,'captured_source',path=name)
        for name,digest in RTL.items():check(manifest.get(name)==digest,'baseline_preserved',path=name)
        check(manifest.get(CORE)==CORE_SHA,'candidate_core')
        for name in ('experiments/application_sensor_paths/audit.py','experiments/max31855/audit.py',
                     'experiments/max31855_linux/audit.py','experiments/linux_integration/provenance.py',
                     'experiments/max31855_clock40/audit.py','experiments/max31855_clock40/plan.py',
                     'demo/asic-bringup/clock_profiles.py'):
            current=sha(ROOT/name)
            prior=(reaudit and name=='experiments/max31855_clock40/audit.py' and
                   manifest.get(name)==EXECUTED_AUDITOR_SHA)
            check(manifest.get(name)==current or prior,'observer_source',path=name)
        ids=[c['name'] for c in plan['cases']]+['constant_'+p['name'] for p in plan['constant_profiles']]
        expected=[(p['clock_profile'],name) for p in plan['clocks'] for name in ids]
        observed=[(r['clock_profile'],r['case_id']) for r in report['cases']]
        check(observed==expected if not partial else bool(observed) and all(x in expected for x in observed),'case_matrix')
        inputs=read(folder/'inputs.json'); kernel=read(folder/'dependency-source/original-kernel-build.json')
        check(kernel['revision']==REVISION and kernel['archive_sha256']==ARCHIVE,'kernel_source')
        utility=read(folder/'dependency-source/utility/build.json')
        check(utility['specialized_main_sha256']==SPECIALIZED_SOURCE_SHA and
              sha(folder/'dependency-source/utility/source/iio_max31855_fault_buffer.c')==SPECIALIZED_SOURCE_SHA,
              'current_specialized_source')
        for name,digest in utility['source_hashes'].items():
            check(sha(folder/'dependency-source/utility'/name)==digest,'utility_source',path=name)
        for record in report['cases']:
            name=record['case_id']; selected=next(p for p in plan['clocks'] if p['clock_profile']==record['clock_profile'])
            is_constant=record['kind']=='constant'
            spec=next(c for c in (plan['constant_profiles'] if is_constant else plan['cases']) if c['name']==record['profile'])
            words=[spec['raw_word']]*8 if is_constant else stream.words_for(plan,spec)
            build_dir=folder/'build'/('constants' if is_constant else name)
            path=folder/selected['clock_profile']/name; build=read(build_dir/'build.json')
            ex=read(path/'execution.json'); bins=build['binary_hashes']
            if not is_constant: check(build['case']==spec and build['wire_words']==words,'case_plan',case=name)
            check(sha(build_dir/'guest.c')==build['guest_source_sha256'],'guest_source',case=name)
            for n,d in stream.BINARIES.items():check(bins[n]==d,'kernel_dependency',binary=n)
            wanted=utility['binaries']['iio_max31855_fault_buffer'] if is_constant or spec['utility']=='specialized' else stream.GENERIC_UTILITY if spec['utility']=='scale_only' else inputs['wrapper_sha256']
            check(bins['iio_generic_buffer']==wanted,'application_binary')
            check(ex['error'] is None and ex['qemu_exit']==0 and record['transfers']==len(words) and
                  sha(path/'execution.json')==record['execution_sha256'],'execution_binding')
            for key,n in [('kernel_sha256','Image'),('guest_sha256','guest'),('fixture_sha256','kernel_fixture.ko'),('utility_sha256','iio_generic_buffer')]:
                check(ex[key]==bins[n],'executed_binary',binary=n)
            for n,digest in bins.items():check(sha(build_dir/'binaries'/n)==digest,'binary_bytes',binary=n)
            check(sha(path/'initramfs.cpio.gz')==ex['initramfs_sha256'],'initramfs_bytes')
            payload=cpio_files(gzip.decompress((path/'initramfs.cpio.gz').read_bytes()))
            for n in ('guest','kernel_fixture.ko','iio_generic_buffer'):
                check(hashlib.sha256(payload[n]).hexdigest()==bins[n],'boot_payload',binary=n)
            text=(path/'console.log').read_text()
            console=constant_console(text,record['profile'],plan) if is_constant else stream.audit_console(text,spec,words)
            expected_trigger='sysfstrig0' if not is_constant and spec['utility']=='scale_only' else 'NONE'
            check(re.findall(r'^MX_TRIGGER_AFTER value=(\S+)\r?$',text,re.M)==[expected_trigger],
                  'kernel_trigger_cleanup',case=name)
            wire=stream.audit_wire(path,words)
            timing=clock_capture(path/'wire',selected,manifest,
                initial_word=spec['raw_word'] if is_constant else '01941400',expected_words=words)
            release=release_bound(path,selected)
            for label,result in [('console',console),('wire',wire),('clock',timing),('release',release)]:
                check(result['passed'],label,case=name,clock=selected['clock_profile'],details=result['errors'])
            cases.append(dict(name=name,clock_profile=selected['clock_profile'],console=console,wire=wire,clock=timing,release=release))
        check([p['clock_profile'] for p in report['watchdogs']]==[p['clock_profile'] for p in plan['clocks']],'watchdog_matrix')
        for selected in plan['clocks']:
            result=watchdog(folder/selected['clock_profile']/'watchdog',selected,manifest)
            check(result['passed'],'watchdog',clock=selected['clock_profile'],details=result['errors'])
            stalls.append(dict(clock_profile=selected['clock_profile'],result=result))
        for selected in plan['clocks']:
            group=folder/selected['clock_profile']
            if (group/'stream_recovery').exists() and (group/'generic_control').exists():
                check(sha(group/'stream_recovery/wire/trace.csv')==sha(group/'generic_control/wire/trace.csv'),
                      'same_negative_control_wire',clock=selected['clock_profile'])
    except (OSError,ValueError,KeyError,TypeError,IndexError,StopIteration) as error:
        check(False,'input_error',detail=str(error))
    return checks.result(cases=cases,watchdogs=stalls,partial=partial,
        case_count=len(cases),limits=make()['limits'],auditor_sha256=sha(__file__),reaudit=reaudit,
        executed_auditor_sha256=manifest.get('experiments/max31855_clock40/audit.py') if 'manifest' in locals() else None)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--partial',action='store_true')
    parser.add_argument('--reaudit',action='store_true',help='Allow the exact retained earlier observer; all execution sources remain verified')
    args=parser.parse_args();result=audit(args.input,args.partial,args.reaudit)
    with args.output.open('x') as stream_out:json.dump(result,stream_out,indent=2,sort_keys=True);stream_out.write('\n')
    print(json.dumps(dict(passed=result['passed'],cases=result['metrics']['case_count'],errors=result['errors'])))
    raise SystemExit(not result['passed'])
