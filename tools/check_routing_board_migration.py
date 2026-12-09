#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verify and re-audit the compact fresh flex-v3 board/Linux evidence packet.

This reads retained digital observations. It does not execute RTL, boot QEMU,
restore omitted kernel binaries or establish physical-board behavior.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def sha(path):
    require(path.is_file() and not path.is_symlink(),'missing or linked input: '+str(path))
    return hashlib.sha256(path.read_bytes()).hexdigest()
def read(path):return json.loads(path.read_text())
def require(value,message):
    if not value:raise ValueError(message)


def verify_sources(directory,manifest_name,subdir):
    for name,digest in read(directory/manifest_name).items():
        require(sha(directory/subdir/name)==digest,'snapshot drift: '+name)


def verify_case(case,execution):
    require(read(case/'execution.json')==execution,'suite/case receipt differs')
    require(execution['simulator_passed'] and execution['qemu_exit']==execution['simulator_exit']==0 and not execution['infrastructure_error'],'case execution failed')
    tests=list(ET.parse(case/'results.xml').iter('testcase'))
    require(len(tests)==1 and all(tests[0].find(tag) is None for tag in ('failure','error','skipped')),'simulator XML failed')


def check(packet, root=ROOT):
    root=Path(root).resolve()
    packet=Path(packet)
    from experiments.asic_board_loader.audit import audit as manual
    from experiments.continuous_board.audit import check as continuous
    from experiments.linux_integration.audit import audit_observations, interface
    from experiments.race_window import audit as race
    from experiments.race_window import audit_console
    manifest=read(packet/'manifest.json')
    for name,digest in manifest['current_sources'].items():
        require(not Path(name).is_absolute() and '..' not in Path(name).parts,'unsafe current source path')
        require(sha(root/name)==digest,'current source differs from tested packet: '+name)
    for name,digest in manifest.get('prior_attempts',{}).items():
        require(not Path(name).is_absolute() and '..' not in Path(name).parts,'unsafe prior-attempt path')
        require(sha(packet/name)==digest,'historical prior-attempt artifact drift: '+name)
    archive_name=Path(manifest['archive']['path'])
    require(not archive_name.is_absolute() and len(archive_name.parts)==1,'unsafe archive path')
    archive=packet/archive_name
    require(sha(archive)==manifest['archive']['sha256'],'archive hash mismatch')
    with tempfile.TemporaryDirectory(prefix='routing-migration-') as temporary:
        folder=Path(temporary)
        with tarfile.open(archive,'r:xz') as stream:
            members=stream.getmembers()
            require(len(members)==len(manifest['members']) and {m.name for m in members}==set(manifest['members']),'archive inventory mismatch')
            for member in members:
                require(member.isfile() and not Path(member.name).is_absolute() and '..' not in Path(member.name).parts,'unsafe archive member')
                content=stream.extractfile(member).read()
                require(hashlib.sha256(content).hexdigest()==manifest['members'][member.name],'archive member drift: '+member.name)
                dest=folder/member.name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(content)
        boards=[]
        for kind,checker in (('manual',manual),('continuous',continuous)):
            for engine in (0,1):
                directory=folder/(kind+'-e'+str(engine))
                result=checker(directory)
                require(result==read(directory/'audit.json'),'board re-audit differs')
                require(result['hardware_profile']=='flex-v3' and result['engine']==engine,'board profile/engine mismatch')
                require(result['cross_bank_configurations']>0,'board cross-bank configuration missing')
                require(read(directory/'audit-controls.json')['status']=='passed','board evidence controls failed')
                boards.append(dict(kind=kind,engine=engine,route_commits=result['route_commits'],cross_bank_configurations=result['cross_bank_configurations']))
        directory=folder/'linux';verify_sources(directory,'source-manifest.json','sources')
        suite=read(directory/'execution-summary.json');report=read(directory/'audit.json')
        require(suite['status']=='executed' and suite['sources_unchanged'],'Linux suite incomplete')
        require(len(suite['cases'])==9 and {(c['variant'],c['condition']) for c in suite['cases']}=={(v,c) for v in ('old','race_fix','complete_fix') for c in ('none','before','late')},'Linux inventory differs')
        expected={(c['variant'],c['condition']):c for c in report['cases']}
        for execution in suite['cases']:
            case=directory/(execution['variant']+'-'+execution['condition']);verify_case(case,execution)
            obs=read(case/'wire/observations.json')
            require(interface(obs)==interface(execution)==interface(suite),'Linux interface declarations disagree')
            actual=audit_observations(obs,execution['variant'],execution['condition'],(case/'console.log').read_text())
            recorded=expected[(execution['variant'],execution['condition'])]
            require(actual=={k:v for k,v in recorded.items() if k!='evidence_sha256'},'Linux raw re-audit differs')
            require(all(sha(case/name)==digest for name,digest in recorded['evidence_sha256'].items()),'Linux raw binding differs')
        directory=folder/'race';verify_sources(directory,'source-manifest.json','sources')
        suite=read(directory/'execution-summary.json');plan=read(directory/'plan.json');freeze=read(directory/'plan-freeze.json')
        report=read(directory/'audit-adapted.json');original=read(directory/'audit.json')
        race.validate_inventory(plan,suite)
        require(freeze['source_manifest']==read(directory/'source-manifest.json') and freeze['plan_sha256']==sha(directory/'plan.json'),'race pre-execution freeze differs')
        normalizations=audit_console.normalization_inventory(directory)
        audit_console.check_preflight(read(directory/'source-manifest.json'),original,sha(directory/'plan.json'),sha(directory/'source-manifest.json'),normalizations,sha(root/'experiments/race_window/audit_console.py'))
        disclosure=report['post_observation_parser_repair']
        require(disclosure['adapter_was_frozen_for_this_run'] and disclosure['normalizations']==normalizations and disclosure['original_auditor_report_sha256']==sha(directory/'audit.json'),'console repair disclosure differs')
        require(report['status']=='qualified' and not report['qualification_failures'] and not report['prediction_discrepancies'],'race qualification failed')
        expected={(c['variant'],c['case_id']):c for c in report['cases']};specs={s['id']:s for s in plan['cases']}
        inputs=read(directory/'input-binaries.json')
        require({k:v for k,v in inputs.items() if k!='artifact_directory'}=={k:v for k,v in freeze['input_binaries'].items() if k!='artifact_directory'},'race binary receipt differs from freeze')
        for execution in suite['cases']:
            case=directory/(execution['variant']+'-'+execution['case_id']);verify_case(case,execution)
            obs=read(case/'wire/observations.json')
            require(interface(obs)==interface(execution)==interface(suite)==interface(freeze),'race interface declarations disagree')
            require(all(execution[k]==inputs[k] for k in ('kernel_sha256','fixture_sha256','guest_sha256')),'race binary identity receipt differs')
            actual=audit_console.audit_observations(obs,execution['variant'],specs[execution['case_id']],(case/'console.log').read_text())
            recorded=expected[(execution['variant'],execution['case_id'])]
            require(actual=={k:v for k,v in recorded.items() if k!='evidence_sha256'},'race raw re-audit differs')
            for name,digest in recorded['evidence_sha256'].items():
                if name!='initramfs.cpio.gz':require(sha(case/name)==digest,'race raw binding differs: '+name)
        verify_sources(folder/'host','source-manifest.json','sources')
        for relative in ('linux/audit-controls.json','linux/routing-controls.json','race/audit-controls.json','host/execution.json'):
            require(read(folder/relative)['status']=='passed','failed retained controls: '+relative)
        return dict(status='passed',board_runs=boards,linux_cases=9,race_cases=30,source_bindings=len(manifest['current_sources']),archive_members=len(manifest['members']),console_suffix_normalizations=sum(len(n['changes']) for n in normalizations),historical_prior_files=len(manifest.get('prior_attempts',{})),scope=manifest['scope'])


def verify(root=ROOT):
    """Packager entry point; bind all live sources to the supplied checkout."""
    root=Path(root).resolve()
    return check(root/'results/pin_routing_board_migration', root=root)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--packet',type=Path,default=ROOT/'results/pin_routing_board_migration');a=p.parse_args()
    print(json.dumps(check(a.packet),indent=2))
