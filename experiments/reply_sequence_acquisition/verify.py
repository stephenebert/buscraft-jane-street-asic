#!/usr/bin/env python3
"""Verify captured boot bytes, firmware, dependencies and independent observations."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.identity_regression.run import RTL, need, sha, save
from experiments.linux_integration.provenance import cpio_files
from experiments.application_sensor_paths.audit import BINARIES
from experiments.reply_sequence.linux.run import IMAGE, UTILITY_SOURCES
from experiments.reply_sequence.linux.verify import QUALIFIED_IMAGE_SHA256
from experiments.reply_sequence_acquisition.audit import audit

# Verifier revisions used by the two preserved successful packet schemas.
# The entire captured source is hash-checked below; these pins permit a newer
# repository verifier to re-audit old observations without rewriting them.
RECORDED_VERIFIER_HASHES = {
    "133bb7c22ded0ca6a74fbeb1c4eeab7370594495de89abbb3f108589f4922b38",  # cached-runtime packet, b206537
    "15236bbee6ba54b5391f89fe18ad81c56f7a0fe49b4f9a7ffb3b73431ac4da0d",  # fresh-runtime packet, 7a147a0
}

APP_SHA256 = 'b2fae4577e1b9cb22ddf824d7c8a88ba690b2b4c6dab3bba984d2ddeb4478898'
CASES = [('extra-0', 0), ('extra-1', 1), ('extra-7', 7),
         ('missing-arm-control', 0), ('no-advance-control', 0)]


def verify_runtime(folder, launch):
    """Check saved runtime provenance without Docker or the original build path."""
    need(launch['network'] == 'none', 'runtime/network differs')
    binding = launch.get('runtime_binding')
    if binding is None:
        need(launch['runtime'] == IMAGE, 'legacy runtime differs')
        return None
    from tools.build_buscraft40_runtime import RECIPES, verify_receipt
    need(binding.get('schema') == 'buscraft-acquisition-runtime-v1' and
         binding.get('mode') == 'fresh-receipt' and
         binding.get('receipt') == 'runtime-build/runtime.json', 'runtime binding schema differs')
    sources = ('tools/build_buscraft40_runtime.py', 'tools/package_buscraft40.py')
    need(set(binding['verifier_sources']) == set(sources), 'runtime verifier source inventory differs')
    for name in sources:
        need(binding['verifier_sources'][name] == launch['source_hashes'].get(name) ==
             sha(folder/'source'/name) == sha(ROOT/name), 'runtime verifier source differs: '+name)
    directory = folder/'runtime-build'
    expected = {'runtime.json', 'reviewer.iid', 'linux.iid', 'reviewer-build.log', 'linux-build.log'}
    expected.update('recipes/'+name for name in RECIPES)
    names = set(binding['files'])
    need(expected <= names <= expected | {'progress.json'}, 'runtime bundle inventory differs')
    need(directory.is_dir() and not directory.is_symlink(), 'runtime bundle directory differs')
    entries = list(directory.rglob('*'))
    need(not any(p.is_symlink() for p in entries), 'runtime bundle contains a symlink')
    need({str(p.relative_to(directory)) for p in entries if p.is_file()} == names,
         'runtime bundle contains missing or unrecorded files')
    for name, digest in binding['files'].items():
        need(sha(directory/name) == digest, 'runtime bundle file differs: '+name)
    need(binding['receipt_sha256'] == binding['files']['runtime.json'], 'runtime receipt hash differs')
    selected = verify_receipt(directory/'runtime.json', endpoint=None, live=False)
    need(selected == launch['runtime'], 'selected runtime differs from receipt')
    receipt = json.loads((directory/'runtime.json').read_text())
    image = json.loads((folder/'image-inspect.json').read_text())
    need(sha(folder/'image-inspect.json') == launch['image_inspect_sha256'], 'runtime inspection file differs')
    need(image['Id'] == selected and image['Os'] == 'linux' and image['Architecture'] == 'arm64' and
         image['RootFS'] == receipt['images']['linux']['RootFS'], 'inspected runtime differs from receipt')
    command = launch['command']
    need(isinstance(command, list) and len(command) > 3 and all(isinstance(x, str) for x in command),
         'runtime launch command differs')
    need(command[1] == '--host' and command[2].startswith('unix:///'), 'runtime launch endpoint is not local')
    mounts = [command[i+1] for i, token in enumerate(command[:-1]) if token == '--mount']
    need(len(mounts) == 2, 'runtime launch mounts differ')
    source = re.fullmatch(r'type=bind,source=(/[^,]+),target=/work,readonly', mounts[0])
    output = re.fullmatch(r'type=bind,source=(/[^,]+),target=/out', mounts[1])
    need(source is not None and output is not None and Path(source[1]) == Path(output[1])/'source',
         'runtime launch source/output mounts differ')
    expected_command = [command[0], '--host', command[2], 'run', '--rm', '--pull', 'never',
        '--network', 'none', '--platform', 'linux/arm64', '--cpus', '2', '--memory', '3g',
        '--mount', mounts[0], '--mount', mounts[1], '--workdir', '/work',
        '--env', 'PYTHONDONTWRITEBYTECODE=1', '--entrypoint', 'python3', selected,
        '-B', '/work/experiments/reply_sequence_acquisition/run.py', '--inside', '--output', '/out']
    need(command == expected_command and launch['exit_code'] == 0, 'runtime launch command or exit differs')
    return dict(mode='fresh-receipt', image=selected, receipt_sha256=binding['receipt_sha256'],
                files_verified=len(names), verifier_sources=binding['verifier_sources'],
                offline_receipt_check=True)


def verify(folder, review_completed_attempt=False, output=None):
    folder = Path(folder)
    launch = json.loads((folder/'launch.json').read_text())
    result = json.loads((folder/'linux-result.json').read_text())
    if review_completed_attempt:
        need(launch['status'] == result['status'] == 'failed' and launch['exit_code'] == 1,
             'completed-attempt review expects the retained aggregate failure')
        need(result.get('error') == "ValueError('Linux acquisition matrix failed; preserve all observations')",
             'unexpected original failure')
    else:
        need(launch['status'] == result['status'] == 'passed', 'execution incomplete')
    runtime_proof = verify_runtime(folder, launch)
    for name, digest in launch['source_hashes'].items():
        need(sha(folder/'source'/name) == digest, 'source snapshot differs: '+name)
    for name, digest in launch['dependency_hashes'].items():
        need(sha(folder/'dependencies'/name) == digest, 'dependency snapshot differs: '+name)
    need(all(launch['source_hashes'][n] == h for n, h in RTL.items()), 'production RTL differs')
    need(all(sha(folder/'dependencies/binaries'/n) == h for n, h in BINARIES.items()), 'qualified Linux dependencies differ')
    need(all(sha(folder/'dependencies/utility'/n) == h for n, h in UTILITY_SOURCES.items()), 'application sources differ')
    audit_name = 'experiments/reply_sequence_acquisition/audit.py'
    need(sha(Path(__file__).with_name('audit.py')) == launch['source_hashes'][audit_name],
         'auditor differs from declared snapshot')
    if not review_completed_attempt:
        recorded = launch['source_hashes']['experiments/reply_sequence_acquisition/verify.py']
        need(recorded in RECORDED_VERIFIER_HASHES | {sha(Path(__file__))},
             'unrecognized captured verifier revision')
    need(sha(folder/'guest.c') == result['build']['guest_source_sha256'], 'derived guest differs')
    built = result['build']['binaries']
    need(built['iio_generic_buffer'] == APP_SHA256, 'unchanged specialized application binary differs')
    need([(x['name'], x['extra_diagnostic_reads']) for x in result['cases']] == CASES, 'case matrix differs')
    observations = []
    good = [int(v, 16) for v in (folder/'extra-0/wire/sensor.hex').read_text().split()]
    need(len(good) == 84 and sha(folder/'extra-0/wire/sensor.hex') == QUALIFIED_IMAGE_SHA256, 'qualified production firmware differs')
    uart_hash = sha(folder/'extra-0/wire/uart.hex')
    for (name, extra), record in zip(CASES, result['cases']):
        case = folder/name
        ex = json.loads((case/'execution.json').read_text())
        need((record['expectation_met'] or (review_completed_attempt and name == 'missing-arm-control'))
             and ex['error'] is None and ex['qemu_exit'] == 0, 'case execution failed: '+name)
        need(sha(case/'execution.json') == record['execution_sha256'], 'execution receipt differs: '+name)
        need(sha(case/'initramfs.cpio.gz') == ex['initramfs_sha256'], 'initramfs differs: '+name)
        payload = cpio_files(gzip.decompress((case/'initramfs.cpio.gz').read_bytes()))
        for binary, key in [('guest', 'guest_sha256'), ('kernel_fixture.ko', 'fixture_sha256'), ('iio_generic_buffer', 'utility_sha256')]:
            digest = hashlib.sha256(payload[binary]).hexdigest()
            need(digest == built[binary] == ex[key] == sha(folder/'binaries'/binary), 'actual boot payload differs: '+name+'/'+binary)
        need(ex['kernel_sha256'] == built['Image'] == BINARIES['Image'] == sha(folder/'binaries/Image'), 'kernel differs')
        need(f'BUSCRAFT_EXTRA_READS={extra} /guest\n'.encode() in payload['init'], 'boot diagnostic count differs')
        need(sha(case/'wire/uart.hex') == uart_hash, 'UART firmware differs across cases')
        firmware = [int(v, 16) for v in (case/'wire/sensor.hex').read_text().split()]
        need(len(firmware) == 84, 'firmware length differs')
        if name == 'no-advance-control':
            need([(a, b) for a, b in zip(good, firmware) if a != b] == [(0x4401, 0x4400)], 'advance control mutation differs')
        else:
            need(firmware == good, 'production firmware differs: '+name)
        observed = audit(case, extra)
        need(observed == record['audit'] == json.loads((case/'audit.json').read_text()), 'independent re-audit differs: '+name)
        direct_rows = re.findall(r'^MX_DIRECT .*$', (case/'console.log').read_text().replace('\r', ''), re.M)
        expected_direct = ['MX_DIRECT channel=temp errno=0 value=101',
                           'MX_DIRECT channel=temp_ambient errno=0 value=320' if name == 'no-advance-control'
                           else 'MX_DIRECT channel=temp_ambient errno=22']
        expected_direct += ['MX_DIRECT channel=temp errno=0 value=-41'] * extra
        need(direct_rows == expected_direct, 'literal original and additional sysfs rows differ: '+name)
        if name.startswith('extra-'):
            need(observed['passed'], 'positive failed: '+name)
        else:
            expected = {'literal_application_rows', 'kernel_response_bytes', 'socket_bytes',
                        'wire_bit_and_hold', 'wire_word'}
            if name == 'missing-arm-control':
                expected |= {'arm_performed', 'public_stop_start_only', 'arm_idle_bus'}
                arm = json.loads((case/'wire/arms.json').read_text())[0]
                frames = json.loads((case/'wire/frames.json').read_text())
                need(arm['start_ns'] == arm['end_ns'] == frames[5]['start_ns'] and not arm['performed'],
                     'omitted arm must have zero duration at acquisition CS assertion')
                need(observed['metrics']['public_arm_requests'] == [], 'missing-arm control contains public commands')
            else:
                expected |= {'original_raw_diagnostics'}
            need(not observed['passed'] and {'literal_application_rows', 'wire_word'} <= set(observed['failure_counts']) <= expected,
                 'negative failed an unrelated transport, SPI, UART or completion invariant: '+name)
        observations.append(dict(name=name, extra_reads=extra, observed_pass=observed['passed'],
            checks=observed['checks'], failures=observed['failure_counts'], metrics=observed['metrics'],
            direct_diagnostic_rows=direct_rows,
            console_sha256=sha(case/'console.log'), trace_sha256=sha(case/'wire/trace.csv'),
            arm_handshake_sha256=sha(case/'arm-handshake.json'), initramfs_sha256=ex['initramfs_sha256']))
    if review_completed_attempt:
        controls = json.loads((folder/'observer-controls.json').read_text())
    else:
        controls = result['observer_controls']
    need([x['name'] for x in controls] == ['missing-arm-record', 'deleted-diagnostic-transfer', 'hidden-acquisition-command'], 'observer control matrix differs')
    for control in controls:
        observed = audit(folder/'observer-controls'/control['name'], 0)
        need(control['detected'] and observed == control['audit'] and not observed['passed']
             and control['expected_failure'] in observed['failure_counts'], 'observer control not rejected')
    proof = dict(status='passed', source_verifier_sha256=sha(Path(__file__)),
        auditor_sha256=sha(Path(__file__).with_name('audit.py')), launch_sha256=sha(folder/'launch.json'),
        result_sha256=sha(folder/'linux-result.json'), qualified_firmware_sha256=QUALIFIED_IMAGE_SHA256,
        firmware_words=84, boot_payloads_verified=True, cases=observations,
        observer_controls=[dict(name=x['name'], rejected=True, error=x['expected_failure']) for x in controls])
    if runtime_proof is not None:
        proof['runtime_verification'] = runtime_proof
    if review_completed_attempt:
        proof['retained_failed_attempt_review'] = dict(
            original_launch_status=launch['status'], original_result_status=result['status'],
            original_result_sha256=sha(folder/'linux-result.json'),
            source_verifier_in_original_snapshot=False,
            explanation='All five boots completed. The aggregate rejected the missing-arm negative because its failure allowlist omitted arm_idle_bus. The omitted arm has no duration and coincides with the next CS assertion; the interval helper therefore observes selected CS. Independent re-audit requires zero arm duration, no public commands, the expected wrong wire and application rows, and all generic SPI/UART/transport/completion invariants. No raw observation or original result was edited; no positive acceptance was relaxed.',
            observer_controls_sha256=sha(folder/'observer-controls.json'))
    save(Path(output) if output is not None else folder/'independent-verification.json', proof)
    return proof


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', required=True, type=Path)
    p.add_argument('--review-completed-attempt', action='store_true', help='audit the retained first aggregate failure without rerunning or rewriting it')
    p.add_argument('--output', type=Path, help='write the independent report outside the captured evidence')
    args = p.parse_args()
    proof = verify(args.input.resolve(), args.review_completed_attempt, args.output)
    print(json.dumps(dict(status=proof['status'], cases=len(proof['cases']), controls=len(proof['observer_controls']))))
