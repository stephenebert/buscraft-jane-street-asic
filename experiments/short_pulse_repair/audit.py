# SPDX-License-Identifier: Apache-2.0
"""Frozen wire observer extended only to declared falling/both subscriptions."""
import gzip
import hashlib
import json
from pathlib import Path

from experiments.short_pulse_linux import audit as base, startup_adapter as startup
from experiments.race_window import audit_console_v2 as framing


def observer():
    path=Path(base.__file__)
    base.require(base.sha(path)==startup.ORIGINAL_SHA256,'historical observer changed')
    code=path.read_text()
    old="    for edge, _ in events: require(int(edge) == 1, 'not requested rising edge'); event_mask |= 1 << int(edge)"
    new="    for edge, _ in events: require(int(edge) in spec['allowed_event_ids'], 'not requested edge'); event_mask |= 1 << int(edge)"
    for before,after in [(startup.OLD_ASSERTION,startup.NEW_ASSERTION),(old,new)]:
        base.require(code.count(before)==1,'exact observer extension anchor absent')
        code=code.replace(before,after,1)
    namespace={'__name__':'short_pulse_repair_observer','__file__':str(path)}
    exec(compile(code,str(Path(__file__))+'::declared-edge-extension','exec'),namespace)
    return namespace['audit_observations'],hashlib.sha256(code.encode()).hexdigest()


def audit(output):
    output=Path(output); read=base.read; require=base.require
    freeze=read(output/'freeze.json'); plan=read(output/'plan.json')
    require(base.sha(output/'plan.json')==freeze['plan_sha256'],'plan drift')
    require(base.sha(output/'programs.json')==freeze['programs_sha256'],'program drift')
    for name,digest in freeze['sources'].items():
        require(base.sha(output/'sources'/name)==digest,'source snapshot drift: '+name)
        require(base.sha(base.ROOT/name)==digest,'executed source drift: '+name)
    for name,digest in freeze['binaries'].items():
        require(base.sha(output/name)==digest,'binary drift: '+name)
    for name,digest in freeze['build_files'].items():
        require(base.sha(output/name)==digest,'build source/receipt drift: '+name)
    framing.check_helpers()
    observe,observer_sha=observer()
    results=[]; failures=[]
    for spec in plan['cases']:
        for variant in plan['variants']:
            case=output/'matrix'/(variant+'-'+spec['id'])
            try:
                ex=read(case/'execution.json')
                require(ex['simulator_passed'] and ex['qemu_exit']==ex['simulator_exit']==0 and not ex['infrastructure_error'],'execution failed')
                expected={'kernel_fixture.ko':freeze['binaries']['kernel_fixture.ko'],
                    'guest':freeze['binaries']['guests/'+spec['edge_request']],
                    'regmap-i2c.ko':freeze['binaries']['artifacts/kernel-artifacts/regmap-i2c.ko']}
                for name in ('pinctrl-mcp23s08.ko','pinctrl-mcp23s08_i2c.ko'):
                    expected[name]=freeze['binaries']['artifacts/driver-modules/'+variant+'/'+name]
                require(base.sha(case/'initramfs.cpio.gz')==ex['initramfs_sha256'],'initramfs drift')
                archive=base.cpio_files(gzip.decompress((case/'initramfs.cpio.gz').read_bytes()))
                for name,digest in expected.items():
                    require(hashlib.sha256(archive[name]).hexdigest()==digest==base.sha(case/'rootfs'/name),'boot input mismatch: '+name)
                require(ex['kernel_sha256']==freeze['binaries']['artifacts/kernel-artifacts/Image'],'kernel receipt mismatch')
                require(ex['guest_sha256']==expected['guest'] and ex['fixture_sha256']==expected['kernel_fixture.ko'],'guest/fixture receipt mismatch')
                obs=read(case/'wire/observations.json'); isolated=read(case/'wire/uart-isolated.json')
                programs=read(output/'programs.json')
                require(obs['program_words']==programs['cases'][spec['id']]['words'],'pulse differs from frozen program')
                require(obs['short_pulse']['uart_program_words']==programs['uart']['words'],'UART differs from freeze')
                console,changes=framing.normalize_console((case/'console.log').read_text())
                result=observe(obs,variant,spec,console,isolated)
                import re
                result['actual_event_ids']=[int(x) for x in re.findall(r'^LI_EVENT id=(\d+)',console,re.M)]
                result['edge_request']=spec['edge_request']
                result['console_normalizations']=changes
                result['evidence_sha256']={name:base.sha(case/name) for name in ('console.log','execution.json','commands.json','wire/observations.json','wire/uart-isolated.json')}
                results.append(result)
            except Exception as error: failures.append(dict(case=case.name,error=str(error)))
    # Each paired input is the same program, guest, fixture, RTL and device.
    mismatches=[dict(case=r['variant']+'-'+r['case_id'],**d) for r in results for d in r['discrepancies']]
    candidate=[m for m in mismatches if m['case'].startswith('capture_fix-')]
    return dict(schema='short-pulse-repair-audit-v1',status='qualified' if not failures else 'qualification_failed',
        candidate_requirements='met' if not candidate and not failures else 'unmet',cases=results,
        qualification_failures=failures,requirement_mismatches=mismatches,
        qualified_cases=len(results),complete_uart_frames=sum(r['uart']['complete_frames'] for r in results),
        observer_sha256=observer_sha,freeze_sha256=base.sha(output/'freeze.json'),limits=plan['limits'])
