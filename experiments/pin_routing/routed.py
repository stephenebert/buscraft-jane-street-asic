#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the unchanged routing fixture on final routed gates, without SDF.

Only a snapshotted copy of run.py supplies its existing raw-result auditor.
The final netlist and PDK models replace RTL in the compile; testbench and
generated firmware remain byte-identical to the accepted RTL experiment.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
RTL = ('src/flex_core.v', 'experiments/pin_routing/rtl/flex_loader.v',
       'experiments/pin_routing/rtl/flex_top.v')
TOP = 'tt_um_stephen_ebert_flex'
GENERATORS = ('tools/uart_program.py', 'tools/protocol_program.py', 'tools/hardware_profile.py')
MODELS = ('sg13cmos5l_stdcell', 'sg13cmos5l_io')
# Companion primitives from the same pinned PDK, also used by the qualified
# flex-v2 gate checks. Physical preflight lists cell models but not this file.
UDP_SHA256 = '5491a3edf7468792b5222e7abe057e0583a407c01b2086d4fd44a55b6cf88055'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(value, message):
    if not value:
        raise AssertionError(message)


def read(path):
    return json.loads(Path(path).read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--physical-run', type=Path, required=True)
    parser.add_argument('--rtl-result', type=Path, required=True)
    parser.add_argument('--pdk-root', type=Path, required=True)
    parser.add_argument('--compatibility-controls', type=Path,
                        help='also replay this accepted default-route compatibility fixture')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--iverilog', default=shutil.which('iverilog'))
    parser.add_argument('--vvp', default=shutil.which('vvp'))
    args = parser.parse_args()
    if not args.iverilog or not args.vvp:
        parser.error('supply installed --iverilog and --vvp executables')
    output = args.output.resolve()
    if output.exists():
        parser.error('output already exists; select a fresh path to preserve it')
    output.mkdir(parents=True)
    report = dict(schema='pin-routing-routed-replay-v1', status='running',
                  kind='routed-digital-without-sdf', limits=[
                      'Functional gate replay without SDF or analog pad behavior.',
                      'Physical timing closure is assessed separately by extracted STA.',
                      'Directed cases and captured traces are not exhaustive equivalence.',
                      'No manufactured-silicon or existing-release claim.'])
    hashes, snapshots = {}, {}

    def snapshot(source, relative):
        source = Path(source).resolve()
        require(source.is_file(), 'missing input: ' + str(source))
        digest = sha(source)
        destination = output / 'sources' / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        require(sha(source) == digest == sha(destination), 'changed snapshot: ' + str(source))
        hashes[str(source)] = digest
        snapshots[str(source)] = str(destination)
        return destination

    def command(argv, name):
        result = subprocess.run([str(arg) for arg in argv], cwd=output, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        (output / name).write_text(result.stdout)
        report.setdefault('commands', []).append(dict(argv=[str(arg) for arg in argv],
                                                      returncode=result.returncode, log=name))
        require(result.returncode == 0, 'command failed (%d): %s' % (result.returncode, name))
        return result.stdout

    def compatibility(netlist, models, candidate_hashes):
        controls_dir = args.compatibility_controls.resolve()
        controls = read(snapshot(controls_dir / 'report.json', 'compatibility-reference/controls.json'))
        reference = read(snapshot(controls_dir / 'compatibility/report.json',
                                  'compatibility-reference/report.json'))
        require(controls.get('schema') == 'pin-routing-compatibility-and-controls-v1'
                and controls.get('status') == 'pass' and controls.get('inputs_unchanged') is True
                and controls.get('compatibility') == reference and reference.get('status') == 'pass'
                and reference.get('schema') == 'flexibility-public-port-v1',
                'compatibility reference is not a passed bound control run')
        require(all(controls['source_hashes'].get(name) == candidate_hashes[name] for name in RTL),
                'compatibility reference used different candidate RTL')
        source_root = output / 'compatibility-source'
        for name, digest in controls['compatibility_source_hashes'].items():
            original = snapshot(ROOT / name, 'compatibility-original/' + name)
            require(sha(original) == digest, 'original compatibility source changed: ' + name)
            prepared_copy = controls_dir / 'compatibility_sources' / name
            copied = snapshot(prepared_copy, 'compatibility-adjusted/' + name)
            require(sha(copied) == reference['source_hashes'].get(str(prepared_copy)),
                    'accepted compatibility source changed: ' + name)
            if name == 'experiments/flexibility/testbench.v':
                before = 'reset_all;frame(0,3,2);status(0,8);pass("invalid_readback_selector_rejected");'
                after = before.replace('frame(0,3,2)', 'frame(0,3,6)')
                require(original.read_text().count(before) == 1 and
                        copied.read_text() == original.read_text().replace(before, after),
                        'compatibility fixture contains changes beyond invalid selector 2 to 6')
            else:
                require(sha(copied) == sha(original), 'unapproved compatibility source adjustment: ' + name)
            destination = source_root / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(copied, destination)
        child = output / 'compatibility'
        argv = [sys.executable, '-B', source_root / 'experiments/flexibility/run.py',
                '--output', child, '--netlist', netlist, '--iverilog', args.iverilog, '--vvp', args.vvp]
        for model in models:
            argv += ['--cell-model', model]
        command(argv, 'compatibility-console.log')
        actual = read(child / 'report.json')
        require(actual.get('status') == 'pass' and actual.get('kind') == 'mapped-digital'
                and actual.get('inputs_unchanged') is True and actual.get('compiled_from_snapshots') is True,
                'routed compatibility did not pass from immutable snapshots')
        ref_log = snapshot(controls_dir / 'compatibility/simulation.log', 'compatibility-reference/simulation.log')
        for label, log, receipt in [('RTL', ref_log.read_text(), reference),
                                    ('routed', (child / 'simulation.log').read_text(), actual)]:
            passed = re.findall(r'^PASS (.+)$', log, re.M)
            result = re.findall(r'^RESULT cases=(\d+) assertions=(\d+)$', log, re.M)
            require(len(result) == 1 and len(set(passed)) == len(passed)
                    and passed == receipt['cases'] and len(passed) == receipt['directed_cases']
                    and int(result[0][0]) == len(passed)
                    and int(result[0][1]) == receipt['public_port_assertions'],
                    label + ' compatibility summary differs from raw records')
        fields = ('cases', 'directed_cases', 'public_port_assertions', 'peer_comparison_cycles',
                  'program_words', 'program_hashes', 'decoded_uart', 'uart_start_cycles',
                  'uart_period_core_clocks', 'unchanged_firmware_compatibility')
        require(all(actual.get(key) == reference.get(key) for key in fields),
                'routed compatibility results differ from accepted RTL results')
        trace_cycles = {}
        for name in ('uart_alone.csv', 'uart_peer_activity.csv'):
            original = snapshot(controls_dir / 'compatibility' / name, 'compatibility-reference/' + name)
            # Both paths use the same exact fixture; retain a byte-for-byte trace
            # match in addition to the child runner's independent UART decoder.
            require(original.read_bytes() == (child / name).read_bytes(),
                    'routed default-route trace differs from RTL: ' + name)
            trace_cycles[name] = len(original.read_text().splitlines()) - 1
        return dict(status='pass', directed_cases=actual['directed_cases'],
                    public_port_assertions=actual['public_port_assertions'],
                    decoded_uart=actual['decoded_uart'], report_sha256=sha(child / 'report.json'),
                    fixture_adjustment=controls['compatibility_adjustment'],
                    matched_trace_cycles=trace_cycles, sdf_annotated=False)

    rc = 1
    try:
        physical_run = args.physical_run.resolve()
        prepared = physical_run.parents[1]
        preparation = read(snapshot(prepared / 'preparation.json', 'physical/preparation.json'))
        preflight = read(snapshot(prepared / 'preflight.json', 'physical/preflight.json'))
        require(preparation.get('schema') == 'pin-routing-physical-preparation-v1'
                and preflight.get('schema') == 'pin-routing-physical-preflight-v1'
                and preflight.get('status') == 'passed', 'physical preparation did not pass')
        completion = read(snapshot(prepared / 'completion.json', 'physical/completion.json'))
        require(completion.get('status') == 'passed' and completion.get('exit_code') == 0
                and completion.get('image') == preparation['image']
                and completion.get('state', {}).get('Status') == 'exited'
                and completion.get('state', {}).get('ExitCode') == 0,
                'physical flow did not complete successfully in the prepared image')
        resolved = read(snapshot(physical_run / 'resolved.json', 'physical/resolved.json'))
        prepared_resolved = read(snapshot(prepared / 'preflight-resolved.json',
                                          'physical/preflight-resolved.json'))
        require(resolved == prepared_resolved, 'actual physical configuration differs from preflight')
        require(resolved['VERILOG_FILES'] == ['/input/' + Path(name).name for name in RTL],
                'actual physical source selection differs')
        final_metrics = read(snapshot(physical_run / 'final/metrics.json', 'physical/final-metrics.json'))
        state_files = sorted(physical_run.glob('[0-9]*-*/state_out.json'),
                             key=lambda path: int(path.parent.name.split('-')[0]))
        require(state_files and state_files[-1].parent.name.endswith('-misc-reportmanufacturability'),
                'completed manufacturing report state is missing')
        final_state = read(snapshot(state_files[-1], 'physical/final-state.json'))
        require(final_metrics == final_state['metrics'], 'final metrics differ from last flow state')
        netlist = snapshot(physical_run / 'final/nl' / (TOP + '.nl.v'), 'routed.nl.v')
        selected_netlist = Path(final_state['nl'])
        require(selected_netlist.is_relative_to('/output/runs/candidate'),
                'last state selected a netlist outside the physical run')
        state_netlist = snapshot(prepared / selected_netlist.relative_to('/output'),
                                 'physical/state-selected.nl.v')
        require(sha(netlist) == sha(state_netlist), 'final netlist differs from last flow state')
        report['netlist'] = str(physical_run / 'final/nl' / (TOP + '.nl.v'))
        report['netlist_sha256'] = sha(netlist)
        for name in RTL:
            digest = preparation['candidate_rtl_sha256'][name]
            copied = snapshot(ROOT / name, name)
            supplied = snapshot(prepared / 'input' / Path(name).name, 'physical/' + Path(name).name)
            require(sha(copied) == digest == sha(supplied), 'physical candidate differs: ' + name)

        rtl_dir = args.rtl_result.resolve()
        rtl_receipt = read(snapshot(rtl_dir / 'report.json', 'rtl/report.json'))
        require(rtl_receipt.get('schema') == 'configurable-pin-routing-public-ports-v1'
                and rtl_receipt.get('status') == 'pass' and rtl_receipt.get('inputs_unchanged') is True
                and rtl_receipt.get('compiled_from_snapshots') is True,
                'RTL reference is not a passed immutable snapshot run')
        for name in RTL:
            require(rtl_receipt['source_hashes'].get(str(ROOT / name)) ==
                    preparation['candidate_rtl_sha256'][name],
                    'RTL reference does not bind current physical source: ' + name)
        reference = output / 'rtl-reference'
        reference.mkdir()
        for original, digest in rtl_receipt['source_hashes'].items():
            relative = str(Path(original).relative_to(ROOT))
            copied = snapshot(Path(original), 'rtl-source/' + relative)
            old_snapshot = snapshot(Path(rtl_receipt['source_snapshots'][original]),
                                    'rtl-snapshot/' + relative)
            require(sha(copied) == digest == sha(old_snapshot), 'RTL reference source differs: ' + relative)
        for name, digest in rtl_receipt['evidence_hashes'].items():
            require(Path(name).name == name, 'unsafe reference evidence path')
            copied = snapshot(rtl_dir / name, 'rtl/' + name)
            require(sha(copied) == digest, 'RTL reference evidence changed: ' + name)
            shutil.copyfile(copied, reference / name)
        rtl_log = snapshot(rtl_dir / 'simulation.log', 'rtl/simulation.log')
        auditor_path = Path(snapshots[str(ROOT / 'experiments/pin_routing/run.py')])
        spec = importlib.util.spec_from_file_location('snapshotted_routing_auditor', auditor_path)
        auditor = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(auditor)
        rtl_audit = auditor.audit(reference, rtl_log.read_text())
        require(all(rtl_receipt.get(key) == value for key, value in rtl_audit.items()),
                'RTL receipt differs from fresh audit of its raw observations')

        models = []
        for library in MODELS:
            relative = 'ihp-sg13cmos5l/libs.ref/%s/verilog/%s.v' % (library, library)
            copied = snapshot(args.pdk_root.resolve() / relative, 'pdk/' + library + '.v')
            require(sha(copied) == preflight['resolved_file_sha256']['/assets/pdk/' + relative],
                    'cell model differs from physical preflight: ' + library)
            models.append(copied)
        udp_relative = 'ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog/sg13cmos5l_udp.v'
        udp = snapshot(args.pdk_root.resolve() / udp_relative, 'pdk/sg13cmos5l_udp.v')
        require(sha(udp) == UDP_SHA256, 'UDP primitives differ from the pinned PDK')
        models.append(udp)
        snapshot(Path(__file__), 'routed.py')
        report['tool_hashes'] = {}
        for tool in (args.iverilog, args.vvp, sys.executable):
            executable = Path(tool).resolve()
            report['tool_hashes'][str(executable)] = sha(executable)
            binary = executable.parent.parent / 'libexec' / executable.name
            if binary.is_file():
                report['tool_hashes'][str(binary)] = sha(binary)
        for tool in (args.iverilog, args.vvp):
            command([tool, '-V'], Path(tool).name + '-version.log')

        generator_root = output / 'generator_sources'
        for name in GENERATORS:
            copied = generator_root / name
            copied.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(snapshots[str(ROOT / name)], copied)
        generation_code = ('import json,sys;sys.path.insert(0,sys.argv[1]);'
                           'from tools.uart_program import uart_program;'
                           'from tools.protocol_program import uart_rx_program;'
                           'print(json.dumps(dict(uart_tx=uart_program([165],128,profile="flex-v2"),'
                           'uart_rx=uart_rx_program(128,profile="flex-v2"))))')
        generated = json.loads(command([sys.executable, '-I', '-B', '-c', generation_code, generator_root],
                                       'generated-firmware.json'))
        report['programs'] = {}
        for name, words in generated.items():
            firmware = output / (name + '.hex')
            firmware.write_text(''.join('%04x\n' % word for word in words))
            observed = dict(words=len(words), sha256=sha(firmware))
            require(observed == rtl_receipt['programs'][name], 'generated firmware differs: ' + name)
            report['programs'][name] = observed
        require(set(generated) == set(rtl_receipt['programs']), 'generated firmware set differs')
        testbench = snapshots[str(ROOT / 'experiments/pin_routing/testbench.v')]
        compile_command = [args.iverilog, '-g2012', '-s', 'pin_routing_tb', '-o',
                           output / 'test.vvp', testbench, netlist] + models
        report['compile_command'] = [str(arg) for arg in compile_command]
        command(compile_command, 'compile.log')
        log = command([args.vvp, output / 'test.vvp', '+OUT_DIR=' + str(output)], 'simulation.log')
        gate_audit = auditor.audit(output, log)
        require(gate_audit == rtl_audit, 'routed case results or decoded UART differ from RTL')
        trace_cycles = {}
        for name in rtl_receipt['evidence_hashes']:
            reference_rows = auditor.rows(reference / name)
            observed_rows = auditor.rows(output / name)
            require(observed_rows == reference_rows, 'cycle-exact trace differs: ' + name)
            trace_cycles[name] = len(observed_rows)
        if args.compatibility_controls:
            report['default_route_compatibility'] = compatibility(
                netlist, models, preparation['candidate_rtl_sha256'])
        for original, digest in hashes.items():
            require(sha(original) == digest == sha(snapshots[original]), 'input changed during run: ' + original)
        for tool, digest in report['tool_hashes'].items():
            require(sha(tool) == digest, 'tool changed during run: ' + tool)
        for name in GENERATORS:
            require(sha(generator_root / name) == hashes[str(ROOT / name)], 'copied generator changed')
        for name, program in report['programs'].items():
            require(sha(output / (name + '.hex')) == program['sha256'], 'generated firmware changed')
        report.update(gate_audit)
        report.update(status='pass', inputs_unchanged=True, compiled_from_snapshots=True,
                      rtl_raw_observations_reaudited=True, exact_rtl_trace_match=True,
                      matched_trace_cycles=trace_cycles, sdf_annotated=False)
        rc = 0
    except Exception as error:
        report.update(status='fail', failure=str(error))
    report.update(source_hashes=hashes, source_snapshots=snapshots)
    report['evidence_hashes'] = {str(path.relative_to(output)): sha(path)
                               for path in sorted(output.rglob('*')) if path.is_file()}
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(report['status'].upper(), output / 'report.json')
    if rc:
        print(report['failure'], file=sys.stderr)
    return rc


if __name__ == '__main__':
    sys.exit(main())
