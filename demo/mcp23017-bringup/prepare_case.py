#!/usr/bin/env python3
"""Package one source-bound MCP board case offline; never discover or flash USB.

Hash checks bind supplied local build evidence; they do not attest what is on a
board. Preserve the complete notices/source folders with every kit.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
# Reuse the existing strict JSON/path/copy implementation, read-only.
HELPER=ROOT/'demo/eeprom-bringup/prepare_case.py'
spec=importlib.util.spec_from_file_location('mcp_package_file_helpers',HELPER)
helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
require,sha,load_json,regular,copy_verified=helper.require,helper.sha,helper.load_json,helper.regular,helper.copy_verified
TARGETS=('mcp_host_clear','mcp_host_preserve','mcp_host_fixed_clear','mcp_host_fixed_preserve','mcp_host_stale','mcp_host_no_event','mcp_host_stopped','mcp_controller_old','mcp_controller_fixed','mcp_controller_old_no_dump','mcp_controller_fixed_no_dump','mcp_controller_old_no_event','mcp_controller_fixed_no_event','mcp_recorder','mcp_host_probe')
# Deliberately fixed reviewed inventories. A supplied report cannot silently
# remove the check for an inconvenient source by dropping its entry.
PICO_SOURCES=frozenset('demo/mcp23017-bringup/'+name for name in (
    'build.py','CMakeLists.txt','targets.py','package_notices.py','host_main.c',
    'host.c','host.h','effect_session.c','effect_session.h','generate_program.py',
    'controller_bringup_main.c','controller_linux.c','controller_linux.h',
    'controller_generate.py','recorder_main.c','recorder_capture.c',
    'recorder_capture.h','recorder_capture.pio')) | frozenset((
    'LICENSE','NOTICE','demo/setup_tools.py','demo/package_firmware_notices.py',
    'demo/eeprom-pico/capture.c','demo/eeprom-pico/capture.h','demo/eeprom-pico/capture.pio',
    'demo/eeprom-bringup/probe_main.c','demo/eeprom-bringup/measurement_capture.c',
    'demo/eeprom-bringup/measurement_capture.h','demo/eeprom-bringup/measurement_capture.pio',
    'experiments/mcp23017_effect_firmware.py','experiments/mcp23017_debugfs_source.py',
    'experiments/mcp23x17_source.py','tools/protocol_program.py','tools/uart_program.py',
    'docs/archive/peripherals/mcp23017-board-plan.md','fpga/ulx3s-mcp/pin-map.json'))
FPGA_SOURCES=frozenset('fpga/ulx3s-mcp/'+name for name in (
    'README.md','THIRD_PARTY.md','board-sources.json','build.py','pin-map.json',
    'runtime-lock.json','tb_mcp_wrapper.v','tb_mcp_wrapper_gate.v','test_build.py',
    'ulx3s_mcp.lpf','ulx3s_mcp_io.v','ulx3s_mcp_top.v','verify_sources.py')) | frozenset((
    'LICENSE','NOTICE','experiments/mcp23017_effect_firmware.py','fpga/ulx3s/ulx3s_pll.v',
    'src/programmable_output.v','src/project.v','tools/protocol_program.py'))
NOTICE_REQUIRED=helper.NOTICE_FILES|{'LINUX-LICENSE.GPL-2.0','LINUX-ATTRIBUTION.txt','LINUX-manifest.json','LINUX-debugfs.inc','LINUX-declarations.inc','LINUX-driver.inc','LINUX-regmap.inc','GENERATED-mcp23017_program.h','LOCAL-cases.json','LOCAL-wiring.json'}
WARNING='Calibration is a separate isolated mode: power off/isolate before moving host GP28 from policy to clock probe. Never connect the push-pull clock probe to a host GP28 policy output. Restore and inspect the trial wiring before using the HOST trial image.'


def definitions(cmake,name,keys):
    return {target:dict(zip(keys,map(int,values.split()))) for target,values in re.findall(r'^'+name+r'\((\w+) ([0-9 ]+)\)$',cmake,re.M)}


def package_case(build_report,fpga_result,case_id,output,*,notices=None,case_manifest=HERE/'cases.json',wiring=HERE/'wiring.json'):
    outarg=Path(output)
    if outarg.is_symlink():raise FileExistsError('Output is a symlink: '+str(outarg))
    build_report,fpga_result=Path(build_report).resolve(),Path(fpga_result).resolve()
    build,fpga=build_report.parent,fpga_result.parent
    notices=(Path(notices).resolve() if notices is not None else build/'notices')
    output=outarg.resolve();case_manifest=Path(case_manifest).resolve();wiring=Path(wiring).resolve()
    require(not any(output.is_relative_to(p) for p in (build/'firmware',notices,fpga)), 'Output must not be inside source artifacts')
    output.mkdir(parents=True,exist_ok=False)
    manifest=dict(schema='mcp23017-board-case-package-v1',status='error',case_id=case_id,files={},images={},
      device_accessed=False,device_programmed=False,physical_acceptance_verified=False,package_hashes_verified=False,
      packager_sha256=sha(Path(__file__)),helper_sha256=sha(HELPER),calibration_warning=WARNING)
    inputs={}
    def checked(path,expected):
        require(helper.valid_sha(expected) and sha(path)==expected,'Input digest mismatch: '+str(path));inputs[path]=expected;return path
    def document(path):
        value,digest=load_json(path);inputs[path]=digest;return value,digest
    def copy(path,name,digest):
        copy_verified(path,output/name,digest);manifest['files'][name]=digest
    try:
        pico,pico_hash=document(build_report);fpg,fpg_hash=document(fpga_result)
        require(pico.get('status')=='passed','Pico build report is not passed')
        require(len(pico.get('targets',[]))==len(TARGETS) and set(pico['targets'])==set(TARGETS),'Wrong fifteen-target build inventory')
        inventory=pico.get('firmware_sha256',{})
        require(set(inventory)=={'firmware/'+t+'.'+e for t in TARGETS for e in ('elf','bin','uf2','elf.map')},'Incomplete firmware inventory')
        for name,digest in inventory.items():checked(regular(build,name),digest)
        require(fpg.get('status')=='pass' and fpg.get('simulation_checks',0)>0 and fpg.get('irq_clear_cycles')==[9,9],'FPGA build/simulation did not pass')
        require(fpg['audit']['fmax_mhz']['achieved']>=fpg['audit']['fmax_mhz']['constraint']==20,'FPGA internal clock timing failed')
        artifacts=fpg['artifact_sha256'];require('mcp-effect-ulx3s.bit' in artifacts,'Missing MCP FPGA bitstream')
        for name,digest in artifacts.items():checked(regular(fpga,name),digest)
        sources={}
        for report,label,expected_sources in ((pico,'Pico',PICO_SOURCES),(fpg,'FPGA',FPGA_SOURCES)):
            require(set(report.get('source_sha256',{}))==expected_sources,label+' source inventory differs from reviewed inputs')
            for name,digest in report['source_sha256'].items():
                checked(regular(ROOT,name),digest)
                require(name not in sources or sources[name]==digest,'Pico/FPGA source conflict: '+name)
                sources[name]=digest
        # Metadata may be updated independently of a binary build; it must be
        # the current declared case/wiring and separately bound by notices.
        cases,cases_hash=document(case_manifest);wire,wire_hash=document(wiring)
        require(cases_hash==sha(HERE/'cases.json') and wire_hash==sha(HERE/'wiring.json'),'Case/wiring differs from current declaration')
        require(cases.get('schema')=='mcp23017-board-cases-v1' and len(cases.get('cases',{}))==14,'Wrong case declaration')
        require(type(case_id) is str and re.fullmatch(r'[a-z][a-z0-9_]{0,63}',case_id) and case_id in cases['cases'],'Unknown case ID')
        case=cases['cases'][case_id]
        hostdefs=definitions((HERE/'CMakeLists.txt').read_text(),'host_app',('policy','mask','decision_us','stale','event','stall_us'))
        controldefs=definitions((HERE/'CMakeLists.txt').read_text(),'controller_app',('fixed','dump','event'))
        roles=dict(host=case.get('host_target'),controller=case.get('controller_target'),recorder=cases.get('recorder_target'),calibration='mcp_host_probe')
        require(roles['host'] in hostdefs and all(case.get(k)==v for k,v in hostdefs[roles['host']].items()),'Case assigned to wrong host image')
        require(roles['controller'] in controldefs and all(case.get(k)==v for k,v in controldefs[roles['controller']].items()),'Case assigned to wrong controller image')
        require(roles['recorder']=='mcp_recorder','Wrong recorder image')
        for key in ('fpga_map','fpga_sources'):
            ref=wire['provenance'][key];require(fpg['source_sha256'].get(ref['path'])==ref['sha256'],'Wiring is not bound to FPGA source map')
        original_nm=regular(build,'notices/manifest.json')
        original_notice,original_notice_hash=document(original_nm)
        require(original_notice_hash==pico.get('notices_manifest_sha256'),'Original notice digest mismatch')
        nm=regular(notices,'manifest.json');notice,notice_hash=document(nm)
        require(notice.get('schema')=='mcp23017-pico-firmware-notices-v1' and notice.get('status')=='complete' and notice.get('firmware_unchanged') is True,'Notices incomplete')
        if notices==build/'notices':require(notice_hash==pico.get('notices_manifest_sha256'),'Original notice digest mismatch')
        expected={Path(name).name:digest for name,digest in inventory.items() if not name.endswith('.map')}
        require(original_notice.get('schema')=='mcp23017-pico-firmware-notices-v1' and
                original_notice.get('status')=='complete' and original_notice.get('firmware_unchanged') is True and
                original_notice.get('firmware')==expected and
                original_notice.get('tools_record_sha256')==pico['tools_record_sha256'],
                'Original notice provenance differs from build')
        require(notice.get('firmware')==expected,'Notice firmware identities differ from build')
        require(notice.get('tools_record_sha256')==pico['tools_record_sha256'],'Notice compiler/runtime provenance differs')
        files=notice.get('files',{});require(NOTICE_REQUIRED<=set(files),'Required notice/source file missing')
        found={str(p.relative_to(notices)) for p in notices.rglob('*') if p.is_file() or p.is_symlink()}
        require(found==set(files)|{'manifest.json'},'Notice tree differs from manifest')
        for name,info in files.items():
            path=regular(notices,name);require(path.stat().st_size>0,'Empty notice: '+name);checked(path,info['sha256'])
        for name,info in original_notice['files'].items():
            if not name.startswith('LOCAL-'):
                require(name in files and files[name]['sha256']==info['sha256'],
                        'Immutable original notice/source differs: '+name)
        for name,digest in pico['source_sha256'].items():
            if name.startswith('demo/mcp23017-bringup/'):
                local='LOCAL-'+Path(name).name
                require(local in files and files[local]['sha256']==digest,
                        'Notice firmware source differs from build: '+local)
        require(files['LOCAL-cases.json']['sha256']==cases_hash and files['LOCAL-wiring.json']['sha256']==wire_hash,'Notices carry obsolete case/wiring metadata; repackage notices explicitly')
        require(files['GENERATED-mcp23017_program.h']['sha256']==pico['generated_program_sha256'],'Generated program identity differs')
        checked(regular(build,'firmware/generated/mcp23017_program.h'),pico['generated_program_sha256'])
        linux,linux_hash=document(regular(notices,'LINUX-manifest.json'))
        require(len(linux['sources'])==5 and linux.get('unchanged_functions') is True,'Incomplete unchanged Linux source bundle')
        require(files['LINUX-LICENSE.GPL-2.0']['sha256']==linux['license_sha256'],'Linux license identity differs')
        for info in linux['sources'].values():
            name='LINUX-'+info['filename'].replace('/','__')
            require(name in files and files[name]['sha256']==info['sha256'],'Missing/full upstream source mismatch: '+name)
        for name,digest in linux['source_sha256'].items():
            encoded='LINUX-corresponding-source__'+name.replace('/','__')
            require(encoded in files and files[encoded]['sha256']==digest==pico['source_sha256'].get(name),'Controller corresponding source differs: '+name)
        names=dict(host='HOST-'+case_id+'.uf2',controller='CONTROLLER-'+case_id+'.uf2',recorder='RECORDER-mcp23017.uf2',calibration='CALIBRATION/HOST-PROBE-ISOLATED.uf2')
        for role,target in roles.items():
            source='firmware/'+target+'.uf2';digest=inventory[source];copy(build/source,names[role],digest)
            manifest['images'][role]=dict(target=target,path=names[role],sha256=digest)
        bit='mcp-effect-ulx3s.bit';copy(fpga/bit,'MCPFPGA.bit',artifacts[bit]);manifest['images']['fpga']=dict(path='MCPFPGA.bit',sha256=artifacts[bit])
        for path,name,digest in ((build_report,'pico-build-report.json',pico_hash),(fpga_result,'fpga-build-result.json',fpg_hash),(case_manifest,'cases.json',cases_hash),(wiring,'wiring.json',wire_hash),(nm,'notices/manifest.json',notice_hash),(original_nm,'pico-original-notices-manifest.json',original_notice_hash)):
            copy(path,name,digest)
        for name,info in files.items():copy(notices/name,'notices/'+name,info['sha256'])
        for name,digest in sources.items():copy(ROOT/name,'source/'+name,digest)
        copy(HELPER,'source/demo/eeprom-bringup/prepare_case.py',sha(HELPER))
        copy(Path(__file__),'source/demo/mcp23017-bringup/prepare_case.py',sha(Path(__file__)))
        manifest.update(case=case,pico_source_commit=pico['source_commit'],fpga_baseline_commit=fpg['baseline_commit'],source_state='Hashes bind working-tree build inputs; commit IDs are provenance, not a claim that all files were committed.',
          build_report_sha256=pico_hash,fpga_result_sha256=fpg_hash,notices_manifest_sha256=notice_hash,original_notices_manifest_sha256=original_notice_hash,notices_override=notices!=build/'notices',
          notice_scope='Entire fifteen-target firmware notice/source bundle, including all five complete upstream Linux files and GPL license; accompanies selected images unchanged.')
        receipt=dict(schema='mcp23017-board-flash-receipt-template-v1',verified=False,actual_flash_performed=None,
          purpose='Operator template. Packaging has not accessed a device or verified its flashed image.',case_id=case_id,
          operator=None,observed_at=None,board_revision=None,voltage_and_continuity_checked=None,
          calibration_completed=None,calibration_gp28_isolated=None,trial_wiring_restored=None,
          ports=dict(host=None,controller=None,recorder=None),
          images={role:dict(expected_filename=v['path'],expected_sha256=v['sha256'],actual_board_identity=None,flash_observation=None,observed_banner=None) for role,v in manifest['images'].items()})
        for name,value in (('case.json',case),('flash-receipt-template.json',receipt)):
            p=output/name;p.write_text(json.dumps(value,indent=2)+'\n');manifest['files'][name]=sha(p)
        readme='MCP23017 case: '+case_id+'\n\n'+WARNING+'\n\nTrial images: '+', '.join(names[r] for r in ('host','controller','recorder'))+'.\nFPGA: MCPFPGA.bit (separate MCP IRQ/policy profile).\n\nKeep the complete notices/ and source/ directories with these images.\nThe flash receipt is a blank operator template, not a device identity attestation.\nNo board has been programmed or physically qualified by this package.\n'
        (output/'README.txt').write_text(readme);manifest['files']['README.txt']=sha(output/'README.txt')
        for path,digest in inputs.items():require(sha(path)==digest,'Input changed during packaging: '+str(path))
        manifest['source_inputs_sha256']={str(path):digest for path,digest in inputs.items()}
        manifest.update(status='complete',package_hashes_verified=True)
    except Exception as error:
        manifest['error']=str(error);raise
    finally:
        (output/'manifest.json').write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n')
    return manifest


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--build-report',type=Path,required=True);p.add_argument('--fpga-result',type=Path,required=True)
    p.add_argument('--case',required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--notices',type=Path)
    a=p.parse_args();r=package_case(a.build_report,a.fpga_result,a.case,a.output,notices=a.notices)
    print(json.dumps(dict(status=r['status'],output=str(a.output.resolve()),images=len(r['images']),device_programmed=False)))
if __name__=='__main__':main()
