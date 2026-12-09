# SPDX-License-Identifier: Apache-2.0
"""Source/binary-bound observer: explicit counts, ordered labels and live reads."""
import gzip
import hashlib
import json
from pathlib import Path
import re

from experiments.short_pulse_linux import audit as base
from experiments.short_pulse_repair.audit import observer
from experiments.race_window.audit_console_v2 import normalize_console


def audit(output):
    output=Path(output);read=base.read;require=base.require
    freeze=read(output/'freeze.json');plan=read(output/'plan.json');programs=read(output/'programs.json')
    from experiments.application_gpio_paths.plan import make_plan
    from experiments.short_pulse_linux.run import program_manifest
    require(plan == make_plan(), "plan differs from predeclared application requirements")
    require(programs == program_manifest(plan), "firmware differs from declared stimuli")
    require(base.sha(output/'plan.json')==freeze['plan_sha256'],'plan drift')
    require(base.sha(output/'programs.json')==freeze['programs_sha256'],'program drift')
    for name,digest in freeze['sources'].items():
        require(base.sha(output/'sources'/name)==digest,'source snapshot drift: '+name)
        require(base.sha(base.ROOT/name)==digest,'executed source differs: '+name)
    for group in ('binaries','build_files'):
        for name,digest in freeze[group].items():require(base.sha(output/name)==digest,group+' drift: '+name)
    from experiments.application_gpio_paths.binding import verify_derivations
    require(verify_derivations(output,plan)==read(output/'source-derivations.json'),'source derivation binding differs')
    executions=read(output/'execution-summary.json')
    inventory={(v,c['id']) for v in plan['variants'] for c in plan['cases']}
    actual=[(e['variant'],e['case_id']) for e in executions['cases']]
    require(len(actual)==len(inventory)==24 and set(actual)==inventory and not executions['errors'],'incomplete or repeated execution inventory')
    observe,observer_sha=observer();results=[];failures=[]
    for spec in plan['cases']:
        for variant in plan['variants']:
            case=output/'matrix'/(variant+'-'+spec['id'])
            try:
                execution=read(case/'execution.json')
                require(execution in executions['cases'],'unbound execution receipt')
                require((execution['variant'],execution['case_id'])==(variant,spec['id']),'case receipt identity differs from directory')
                qemu=read(case/'commands.json')['qemu']
                require(qemu[qemu.index('-kernel')+1]==freeze['execution_root']+'/artifacts/kernel-artifacts/Image','QEMU kernel path differs')
                require(qemu[qemu.index('-initrd')+1]==freeze['execution_root']+'/matrix/'+case.name+'/initramfs.cpio.gz','QEMU initrd path differs')
                require(execution['simulator_passed'] and execution['qemu_exit']==execution['simulator_exit']==0 and not execution['infrastructure_error'],'execution failure')
                guest_key=f"guests/{spec['abi']}-{spec['edge_request']}-low{int(spec['active_low'])}"
                expected={'guest':freeze['binaries'][guest_key],'kernel_fixture.ko':freeze['binaries']['kernel_fixture.ko'],
                    'regmap-i2c.ko':freeze['binaries']['artifacts/kernel-artifacts/regmap-i2c.ko']}
                for name in ('pinctrl-mcp23s08.ko','pinctrl-mcp23s08_i2c.ko'):
                    expected[name]=freeze['binaries']['artifacts/driver-modules/'+variant+'/'+name]
                require(base.sha(case/'initramfs.cpio.gz')==execution['initramfs_sha256'],'initramfs digest differs')
                archive=base.cpio_files(gzip.decompress((case/'initramfs.cpio.gz').read_bytes()))
                for name,digest in expected.items():
                    require(hashlib.sha256(archive[name]).hexdigest()==digest==base.sha(case/'rootfs'/name),'wrong actual boot bytes: '+name)
                require(execution['kernel_sha256']==freeze['binaries']['artifacts/kernel-artifacts/Image'],'wrong kernel')
                require(execution['guest_sha256']==expected['guest'] and execution['fixture_sha256']==expected['kernel_fixture.ko'],'guest/fixture receipt mismatch')
                obs=read(case/'wire/observations.json');isolated=read(case/'wire/uart-isolated.json')
                require(obs['program_words']==programs['cases'][spec['id']]['words'],'wrong pulse firmware')
                require(obs['short_pulse']['uart_program_words']==programs['uart']['words'],'wrong UART firmware')
                console,changes=normalize_console((case/'console.log').read_text())
                marker=f"BE_REQUEST abi={spec['abi']} edge={spec['edge_request']} active_low={int(spec['active_low'])}"
                require(console.splitlines().count(marker)==1,'missing or wrong ABI/subscription marker')
                live=re.findall(r'^BE_LIVE value=(\d+)\r?$',console,re.M)
                require(len(live)==1,'missing/duplicate live GPIO read')
                result=observe(obs,variant,spec,console,isolated)
                ids=[int(x) for x in re.findall(r'^LI_EVENT id=(\d+) timestamp=\d+\r?$',console,re.M)]
                if ids!=spec['expected_event_ids']:
                    result['discrepancies'].append(dict(field='event_sequence',predicted=spec['expected_event_ids'],observed=ids))
                if int(live[0])!=spec['expected_live_value']:
                    result['discrepancies'].append(dict(field='live_gpio_value',predicted=spec['expected_live_value'],observed=int(live[0])))
                # The explicit event-line value ioctl completes before the
                # summary and must be the last observed ordinary GPIO read.
                last=result['handler_reads'][-1]
                require(last['pointer']==18 and (last['data'][0]&1)^int(spec['active_low'])==int(live[0]),'live value differs from actual GPIO wire response')
                result['v2_metadata'] = check_metadata(console, spec, ids)
                result.update(abi=spec['abi'],active_low=spec['active_low'],actual_event_ids=ids,live_gpio_value=int(live[0]),console_normalizations=changes)
                result['evidence_sha256']={name:base.sha(case/name) for name in ('console.log','execution.json','commands.json','wire/observations.json','wire/uart-isolated.json')}
                results.append(result)
            except Exception as error:failures.append(dict(case=case.name,error=str(error)))
    mismatches=[dict(case=r['variant']+'-'+r['case_id'],**d) for r in results for d in r['discrepancies']]
    return dict(schema='application-gpio-paths-audit-v1',status='qualified' if not failures else 'qualification_failed',
        candidate_requirements='met' if not failures and not any(m['case'].startswith('edge_snapshot-') for m in mismatches) else 'unmet',
        cases=results,qualified_cases=len(results),qualification_failures=failures,requirement_mismatches=mismatches,
        complete_uart_frames=sum(r['uart']['complete_frames'] for r in results),observer_sha256=observer_sha,
        freeze_sha256=base.sha(output/'freeze.json'),limits=plan['limits'])


def check_metadata(console, spec, event_ids):
    """Require complete metadata for every V2 record, including error detection."""
    rows = re.findall(r'^AP_V2 offset=(\d+) seqno=(\d+) line_seqno=(\d+) timestamp=(\d+)\r?$', console, re.M)
    if spec['abi'] == 'v1':
        base.require(not rows, 'V2 metadata in V1 run')
        return []
    base.require(len(rows) == len(event_ids), 'V2 metadata count differs')
    event_times = [int(x) for x in re.findall(r'^LI_EVENT id=\d+ timestamp=(\d+)\r?$', console, re.M)]
    base.require(len(event_times) == len(event_ids), 'V2 event timestamp count differs')
    decoded = []
    for number, (offset, seqno, line_seqno, timestamp) in enumerate(rows, 1):
        fields = tuple(map(int, (offset, seqno, line_seqno, timestamp)))
        base.require(fields[:3] == (0, number, number), 'V2 offset/sequence differs')
        base.require(fields[3] == event_times[number - 1] and fields[3] > 0, 'V2 metadata timestamp differs')
        if decoded:
            base.require(fields[3] >= decoded[-1]['timestamp'], 'V2 timestamps reversed')
        decoded.append(dict(offset=fields[0], seqno=fields[1], line_seqno=fields[2], timestamp=fields[3]))
    return decoded
