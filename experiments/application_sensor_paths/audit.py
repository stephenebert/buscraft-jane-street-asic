#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check mixed sensor streams from public pins through real Linux application output.

Expected values are literal frozen plan rows. No firmware generator, bridge,
register model or application decoder is imported by this observer.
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
from experiments.max31855.audit import Trace, bit, decode_uart
from experiments.max31855_linux.audit import Checks, RTL, REVISION, ARCHIVE
from experiments.linux_integration.provenance import cpio_files

PLAN_SHA = 'bdc2c445ea6e5b3e60e9f13d663f2cad30c617397730b595ab8776e435486a80'
BINARIES = {
    'Image': '9b323796f5300a3978520c34f07652392626852a02d1f07488005dbe7233ae86',
    'config': 'a50d0ada971026ba2eba3a3ac38766e314ad477530a461da9d9d37ce3317f507',
    'kernel_fixture.ko': 'ca7605c1562b7637a2868479387d75f1a5e4ff132052c9e150d63cba10e4fa58',
}
SENSOR_UTILITY = 'd0c60d9792076b6ef9a0a8e8769d793bc59be64978ef9f07225f46dcf04ecc42'
GENERIC_UTILITY = '005a430d0577a197db6ab6b344ab53c7d7b679a15bd30cab241f624d2e6872e6'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def load_plan():
    path = Path(__file__).with_name('plan.json')
    if sha(path) != PLAN_SHA:
        raise ValueError('acceptance plan differs')
    return read(path)


def words_for(plan, case):
    count = case.get('trigger_count', len(case['display_rows']))
    return plan['prefix_words'] + [row.split()[1].split('=')[1] for row in plan['sequence_rows'][:count]]


def audit_console(text, case, words):
    checks = Checks()
    check = checks.check
    text = text.replace('\r', '')
    check(text.count('MAX31855_LINUX_BEGIN') == 1 and text.count('MAX31855_LINUX_END') == 1,
          'guest_session_markers')
    check(re.findall(r'^GUEST_EXIT=(-?\d+)$', text, re.M) == ['0'], 'guest_exit')
    check(re.findall(r'^MX_COMPLETE$', text, re.M) == ['MX_COMPLETE'], 'guest_complete')
    check(not re.search(r'MX_ERROR|FIXTURE_LOAD_FAILED|Kernel panic|BUG:|Oops:', text), 'guest_error')
    check(re.findall(r'MX_BINDING spi_id=(\S+) driver=(\S+) mode=(\d+) speed_hz=(\d+)', text) ==
          [('max31855k','maxim_thermocouple','0','156250')], 'real_driver_binding')
    metadata = re.findall(r'^MX_META ([^=\s]+)=(.*)$', text, re.M)
    values = dict(metadata)
    check(len(metadata) == len(values), 'duplicate_metadata')
    for name, value in {'in_temp_scale':'250','in_temp_ambient_scale':'62.500000',
                        'buffer0/in_temp_type':'be:s14/16>>2','buffer0/in_temp_ambient_type':'be:s12/16>>4',
                        'buffer0/in_temp_en':'1','buffer0/in_temp_ambient_en':'1','buffer0/in_timestamp_en':'0'}.items():
        check(values.get(name) == value, 'channel_metadata', name=name)
    check(re.findall(r'^MX_PHASE (\S+)$', text, re.M) == ['direct','raw','generic'], 'phase_order')
    check(re.findall(r'^MX_DIRECT channel=(\S+) errno=(\d+)(?: value=(-?\d+))?$', text,re.M) ==
          [('temp','0','101'),('temp_ambient','0','320')], 'prefix_direct_reads')
    check(re.findall(r'^MX_RAW index=(\d+) bytes=([0-9a-f]{8})$', text,re.M) ==
          [(str(i),'01941400') for i in range(3)], 'prefix_raw_scans')
    requests = re.findall(r'^MX_REQUEST SPI (\d+) (\d+)$',text,re.M)
    responses = re.findall(r'^MX_RESPONSE DATA (\d+) (-?\d+) ([0-9a-f]{8})$',text,re.M)
    check(requests == [(str(i+1),'4') for i in range(len(words))], 'request_order')
    check(responses == [(str(i+1),'0',w) for i,w in enumerate(words)], 'response_order')
    n=str(len(words))
    check(re.findall(r'^MX_STATE started=(\d+) completed=(\d+) errors=(\d+) busy=(\d+) last_status=(-?\d+)$',text,re.M) ==
          [(n,n,'0','0','0')], 'fixture_accounting')
    check(text.count('MX_GENERIC_ENABLE_BARRIER') == 1 and 'MX_REQUEST SPI 6 4' in text and
          text.index('MX_GENERIC_ENABLE_BARRIER') < text.index('MX_REQUEST SPI 6 4'), 'enable_barrier')
    blocks = re.findall(r'^MX_GENERIC_BEGIN\n(.*?)^MX_GENERIC_END exit=(-?\d+) signal=(\d+)$',text,re.M|re.S)
    check(len(blocks) == 1, 'application_capture')
    content, exit_code, signal = blocks[0] if len(blocks)==1 else ('','','')
    check(exit_code == str(case['exit']) and signal == '0', 'application_exit', observed=exit_code)
    rows = re.findall(r'^MX_DISPLAY .*$', content, re.M)
    requirement = rows == case['display_rows']
    check(requirement == case['complete'], 'display_requirement', expected=case['display_rows'],observed=rows)
    markers = re.findall(r'^MX_INJECT read=(\S+) count=(\d+)$',content,re.M)
    check(markers == ([] if case['injection']=='none' else [(case['injection'],'4')]), 'read_injection_marker')
    errors = re.findall(r'^MAX31855_PARTIAL_SCAN_OR_READ_ERROR bytes=(-?\d+) error=(\d+) raw=([0-9a-f]*)$',content,re.M)
    expected_errors = {'ZERO':[('0','61','')], 'PARTIAL':[('3','74','019414')], 'EIO':[('-1','5','')]}
    check(errors == expected_errors.get(case['injection'],[]), 'fatal_diagnostic', observed=errors)
    check(re.findall(r'^MX_GENERIC_CLEANUP buffer_enabled=(\d+)$',text,re.M) == ['0'], 'buffer_cleanup')
    if case['name']=='generic_control':
        numeric = [line.strip() for line in content.splitlines() if re.fullmatch(r'-?\d+\.\d+\s+-?\d+\.\d+\s*',line)]
        expected = ['25250.000000 20000.000000','25250.000000 20000.000000','-10250.000000 20000.000000',
                    '25250.000000 20000.000000','25250.000000 20000.000000','1250000.000000 85000.000000','0.000000 0.000000']
        check([' '.join(row.split()) for row in numeric] == expected,'generic_control_rows',observed=numeric)
    return checks.result(display_rows=rows, display_requirement_met=requirement,
                         spi_reads=len(words), cleanup_disabled=True if not checks.errors else None)


def audit_wire(folder, words):
    checks = Checks()
    check = checks.check
    wire = Path(folder)/'wire'
    trace = Trace(wire/'trace.csv')
    frames, reloads = read(wire/'frames.json'), read(wire/'reloads.json')
    proof = read(wire/'bridge-proof.json')
    end = proof['end_ns']
    check(trace.times[0] == 0 and trace.times[-1] == end+2, 'trace_duration')
    check(sha(wire/'trace.csv') == proof['trace_sha256'], 'trace_hash')
    check(proof['frames'] == len(words) and len(frames)==len(words) and len(reloads)==len(words), 'frame_count')
    check(all(not row['oe'] & ~0x22 for row in trace.rows), 'output_ownership')
    check(all(row['inputs'] == ((row['pins']&row['oe']) | (row['ext']&~row['oe']&255)) for row in trace.rows), 'resolved_pins')
    transfers = read(Path(folder)/'transfers.json')
    check(transfers == [dict(id=i+1,length=4,received=w,status=0) for i,w in enumerate(words)], 'rpc_bytes')
    with (wire/'samples.csv').open(newline='') as handle:
        samples = list(csv.DictReader(handle))
    check(len(samples)==32*len(words), 'sample_count')
    releases=[]
    for index,(frame,reload,word) in enumerate(zip(frames,reloads,words)):
        start,deselect,finish = frame['start_ns'],frame['cs_rise_ns'],frame['end_ns']
        check(frame['name']=='linux_read_'+str(index+1) and frame['bytes_hex']==word and frame['observed_word']==int(word,16),'frame_identity',frame=index)
        check(reload['word_hex']==word and reload['end_ns']==start and reload['start_ns']<start,'reload_order',frame=index)
        if index:
            check(reload['start_ns']==frames[index-1]['end_ns'],'between_frame_reload',frame=index)
        interval = trace.physical_interval(reload['start_ns'],reload['end_ns'])
        check(all(bit(row,'ext',7)==1 and bit(row,'ext',0)==0 for row in interval),'deselected_reload',frame=index)
        check(deselect-start==208000 and finish-start==211200,'frame_duration',frame=index)
        times=[start+3200*(2*b+1) for b in range(32)]
        check(frame['sample_ns']==times,'sample_schedule',frame=index)
        selected=trace.physical_interval(start,deselect)
        check(all(bit(row,'ext',7)==0 for row in selected),'selected_through_frame',frame=index)
        check(len({row['ui'] for row in selected})==1,'no_host_writes_during_frame',frame=index)
        rises=[t for t in trace.edges('ext',0) if start<t<=deselect]
        check(rises==[t+1 for t in times],'actual_clock_edges',frame=index)
        reconstructed=0
        for bit_index,t in enumerate(times):
            row=trace.at(t,before=True)
            value=bit(row,'inputs',5)
            reconstructed=(reconstructed<<1)|value
            expected=dict(frame=str(index+1),bit=str(bit_index),time_ns=str(t),value=str(value),enabled='1')
            position=32*index+bit_index
            check(bit(row,'oe',5)==1 and position<len(samples) and samples[position]==expected,'public_sample',frame=index,bit=bit_index)
            expected_bit=(int(word,16)>>(31-bit_index))&1
            check(all(bit(r,'oe',5)==1 and bit(r,'pins',5)==expected_bit for r in trace.physical_interval(t-50,t+3200)),
                  'reply_setup_and_high_hold',frame=index,bit=bit_index)
        check(reconstructed==int(word,16),'independently_decoded_word',frame=index,observed=f'{reconstructed:08x}')
        released=trace.physical_interval(deselect+801,finish)
        check(bool(released) and all(bit(row,'oe',5)==0 for row in released),'release_deadline',frame=index)
        releases.append(dict(frame=index+1,off_by_ns=deselect+801))
    uart=decode_uart(trace,1,end)
    check(uart['passed'],'concurrent_uart',details=uart['errors'][:8])
    return checks.result(frames=len(frames),sampled_bits=len(samples),uart_frames=uart['frame_count'],
                         wire_words=words,trace_sha256=sha(wire/'trace.csv'))


def audit(folder, partial=False, observations_only=False):
    folder=Path(folder)
    checks=Checks();check=checks.check;results=[]
    try:
        plan=load_plan()
        report=read(folder/'report.json')
        check(report['schema']=='application-sensor-paths-run-v1' and report['status']=='executed; requires independent application audit' and
              report['plan_sha256']==PLAN_SHA and report['source_unchanged'] is True,'run_identity')
        check(read(folder/'plan.json')==plan,'captured_plan')
        manifest=read(folder/'source-manifest.json')
        for name,digest in manifest.items():
            check(sha(folder/'source'/name)==digest,'captured_source',path=name)
        for name,digest in RTL.items():
            check(manifest.get(name)==digest,'frozen_rtl',path=name)
        for name in ('experiments/max31855/audit.py','experiments/max31855_linux/audit.py','experiments/linux_integration/provenance.py'):
            check(manifest.get(name)==sha(ROOT/name),'observer_dependency_identity',path=name)
        for name in ('audit.py','plan.json','run.py','bridge.py','bridge_tb.v','read_injection.c'):
            check(manifest.get('experiments/application_sensor_paths/'+name)==sha(Path(__file__).with_name(name)),'current_experiment_source',path=name)
        expected_names=[c['name'] for c in plan['cases']]
        names=[c['profile'] for c in report['cases']]
        check(names == expected_names if not partial else names and all(n in expected_names for n in names),'case_matrix')
        inputs=read(folder/'inputs.json')
        receipt=read(folder/'dependency-source/utility/build.json')
        for name,digest in receipt['source_hashes'].items():
            check(sha(folder/'dependency-source/utility'/name)==digest,'utility_source',path=name)
        kernel=read(folder/'dependency-source/original-kernel-build.json')
        check(kernel['revision']==REVISION and kernel['archive_sha256']==ARCHIVE,'kernel_revision')
        for record in report['cases']:
            name=record['profile'];case=next(c for c in plan['cases'] if c['name']==name)
            path=folder/name;build=read(folder/'build'/name/'build.json');execution=read(path/'execution.json')
            bins=build['binary_hashes'];words=words_for(plan,case)
            check(build['case']==case and build['wire_words']==words,'case_plan_binding',case=name)
            check(sha(folder/'build'/name/'guest.c')==build['guest_source_sha256'],'compiled_guest_source',case=name)
            for b,digest in BINARIES.items():
                check(bins[b]==digest,'qualified_kernel_binary',case=name,binary=b)
            wanted=SENSOR_UTILITY if case['utility']=='specialized' else GENERIC_UTILITY if case['utility']=='scale_only' else inputs['wrapper_sha256']
            check(bins['iio_generic_buffer']==wanted,'utility_binary',case=name)
            check(execution['error'] is None and execution['qemu_exit']==0 and record['transfers']==len(words) and sha(path/'execution.json')==record['execution_sha256'],
                  'successful_execution',case=name)
            for key,b in [('kernel_sha256','Image'),('guest_sha256','guest'),('fixture_sha256','kernel_fixture.ko'),('utility_sha256','iio_generic_buffer')]:
                check(execution[key]==bins[b],'executed_binary',case=name,binary=b)
            if not observations_only:
                for b,digest in bins.items():
                    check(sha(folder/'build'/name/'binaries'/b)==digest,'binary_bytes',case=name,binary=b)
                check(sha(path/'initramfs.cpio.gz')==execution['initramfs_sha256'],'initramfs_hash',case=name)
                payload=cpio_files(gzip.decompress((path/'initramfs.cpio.gz').read_bytes()))
                for b in ('guest','kernel_fixture.ko','iio_generic_buffer'):
                    check(hashlib.sha256(payload[b]).hexdigest()==bins[b],'boot_payload',case=name,binary=b)
            console=audit_console((path/'console.log').read_text(),case,words)
            wire=audit_wire(path,words)
            check(console['passed'],'application_observer',case=name,details=console['errors'])
            check(wire['passed'],'wire_observer',case=name,details=wire['errors'][:12])
            results.append(dict(name=name,console=console,wire=wire))
        if 'stream_recovery' in names and 'generic_control' in names:
            check(sha(folder/'stream_recovery/wire/trace.csv')==sha(folder/'generic_control/wire/trace.csv'),'identical_negative_control_wire')
    except (ValueError,KeyError,TypeError,IndexError,OSError) as error:
        check(False,'input_error',detail=str(error))
    return checks.result(cases=results,case_count=len(results),partial=partial,binary_bytes_verified=not observations_only,
                         limits=plan['limits'] if 'plan' in locals() else [])

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--partial',action='store_true')
    p.add_argument('--observations-only',action='store_true')
    a=p.parse_args();result=audit(a.input,a.partial,a.observations_only)
    result['auditor_sha256']=sha(__file__)
    with a.output.open('x') as f:
        json.dump(result,f,indent=2,sort_keys=True);f.write('\n')
    print(json.dumps(dict(passed=result['passed'],checks=result['checks'],errors=result['errors'])))
    raise SystemExit(not result['passed'])
