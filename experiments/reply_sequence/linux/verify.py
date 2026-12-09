#!/usr/bin/env python3
"""Bind real boot payload, generated firmware and public application observations."""
import argparse,gzip,hashlib,json,shutil,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from experiments.linux_integration.provenance import cpio_files
from experiments.identity_regression.run import RTL,need,sha,save
from experiments.reply_sequence.linux.audit import audit


QUALIFIED_IMAGE_SHA256='0cb8a895e175771ef9e4a9110d86de42d3045ab42a2d2e6db1f453433553db3d'


def verify(folder,reference=None):
    launch=json.loads((folder/'launch.json').read_text());result=json.loads((folder/'linux-result.json').read_text())
    need(launch['status']==result['status']=='passed','execution incomplete')
    need(launch['network']=='none','unexpected network')
    for name,digest in launch['source_hashes'].items():need(sha(folder/'source'/name)==digest,'snapshot differs: '+name)
    for name,digest in launch['dependency_hashes'].items():need(sha(folder/'dependencies'/name)==digest,'dependency differs: '+name)
    need(all(launch['source_hashes'][n]==h for n,h in RTL.items()),'candidateRTL mismatch')
    built=result['build']['binaries']
    need(built['iio_generic_buffer']=='b2fae4577e1b9cb22ddf824d7c8a88ba690b2b4c6dab3bba984d2ddeb4478898','specialized application binary changed')
    need(sha(folder/'autonomous/wire/sensor.hex')==QUALIFIED_IMAGE_SHA256,'preloaded image differs from qualified 84-word program')
    if reference is not None:
        need(sha(reference/'hold_last.hex')==QUALIFIED_IMAGE_SHA256,'optional firmware reference differs from qualified image')
    need(len((folder/'autonomous/wire/sensor.hex').read_text().split())==84,'program size differs')
    observations=[]
    for name,autonomous in [('autonomous',True),('reload-control',False),('no-advance-control',True)]:
        case=folder/name;execution=json.loads((case/'execution.json').read_text())
        need(execution['error'] is None and execution['qemu_exit']==0,'Linux execution failed')
        need(sha(case/'initramfs.cpio.gz')==execution['initramfs_sha256'],'boot archive differs')
        payload=cpio_files(gzip.decompress((case/'initramfs.cpio.gz').read_bytes()))
        for binary,key in [('guest','guest_sha256'),('kernel_fixture.ko','fixture_sha256'),('iio_generic_buffer','utility_sha256')]:
            digest=hashlib.sha256(payload[binary]).hexdigest()
            need(digest==built[binary]==execution[key]==sha(folder/'binaries'/binary),'boot payload differs: '+binary)
        need(execution['kernel_sha256']==built['Image']==sha(folder/'binaries/Image'),'kernel image differs')
        observed=audit(case,autonomous)
        if name=='no-advance-control':
            need(not observed['passed'] and 'literal_application_rows' in observed['failure_counts'] and 'wire_word' in observed['failure_counts'],'no-advance realLinux control not rejected')
            good=[int(v,16) for v in (folder/'autonomous/wire/sensor.hex').read_text().split()]
            wrong=[int(v,16) for v in (case/'wire/sensor.hex').read_text().split()]
            differences=[(a,b) for a,b in zip(good,wrong) if a!=b]
            need(len(good)==len(wrong)==84 and differences==[(0x4401,0x4400)],'no-advance image mutation differs')
        else:need(observed['passed'],'independent audit failed: '+name)
        observations.append(dict(case=name,expected_pass=name!='no-advance-control',observed_pass=observed['passed'],**observed['metrics'],console_sha256=sha(case/'console.log'),trace_sha256=sha(case/'wire/trace.csv')))
    controls=folder/'observer-controls';controls.mkdir(exist_ok=False);negatives=[]
    source=folder/'autonomous'
    for name in ('missing_fault_label','host_intervention'):
        target=controls/name;target.mkdir();(target/'wire').mkdir()
        for f in ('console.log','transfers.json'):shutil.copyfile(source/f,target/f)
        for f in ('trace.csv','frames.json','reloads.json','observed.json','bridge-proof.json','clock-edges.csv'):
            shutil.copyfile(source/'wire'/f,target/'wire'/f)
        if name=='missing_fault_label':
            f=target/'console.log';f.write_text(f.read_text().replace('status=FAULT faults=OPEN_CIRCUIT','status=OK faults=NONE'))
            code='literal_application_rows'
        else:
            f=target/'wire/trace.csv';lines=f.read_text().splitlines();parts=lines[-3].split(',');parts[-1]=f'{int(parts[-1],16)^1:02x}';lines[-3]=','.join(parts);f.write_text('\n'.join(lines)+'\n')
            code='autonomy_vs_reload'
        bad=audit(target,True);save(target/'audit.json',bad)
        need(not bad['passed'] and code in bad['failure_counts'],'observer failed to reject '+name)
        negatives.append(dict(name=name,rejected=True,required_error=code))
    proof=dict(status='passed',source_verifier_sha256=sha(Path(__file__)),final_auditor_sha256=sha(Path(__file__).with_name('audit.py')),launch_sha256=sha(folder/'launch.json'),
       result_sha256=sha(folder/'linux-result.json'),firmware_reference_sha256=QUALIFIED_IMAGE_SHA256,
       firmware_words=84,boot_payloads_verified=True,cases=observations,negative_controls=negatives)
    save(folder/'independent-verification.json',proof)
    return proof

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',required=True,type=Path);p.add_argument('--firmware-reference',type=Path,help='optional historical image folder; must match the pinned qualified image')
    a=p.parse_args();r=verify(a.input.resolve(),a.firmware_reference.resolve() if a.firmware_reference else None);print(json.dumps(dict(status=r['status'],cases=len(r['cases']),controls=len(r['negative_controls']))))
