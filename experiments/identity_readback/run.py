#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fresh source-bound RTL evidence; retains failed attempts and negative control."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
BASE = '9c9ca33e41893ab51810c647d0118c54be37b3cf'
sys.path.insert(0, str(ROOT))
from tools.reproduction_inputs import baseline_rtl, executable


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def decode_uart(samples):
    cursor, values, period = 1, [], 128
    while cursor + 10 * period < len(samples):
        if samples[cursor-1:cursor+1] != '10':
            cursor += 1
            continue
        if samples[cursor + period // 2] != '0':
            raise ValueError('UART start')
        value = sum(int(samples[cursor + period + period // 2 + bit * period]) << bit for bit in range(8))
        if samples[cursor + 9 * period + period // 2] != '1':
            raise ValueError('UART stop')
        values.append(value)
        cursor += 10 * period
    if len(values) < 10 or set(values) != {0xA5}:
        raise ValueError('UART payload/count differs: ' + repr(values))
    return values


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--iverilog', type=Path, default=Path('iverilog'))
    ap.add_argument('--vvp', type=Path, default=Path('vvp'))
    args = ap.parse_args()
    args.iverilog, args.vvp = executable(args.iverilog), executable(args.vvp)
    baseline_inputs = {name: baseline_rtl(ROOT, name) for name in ('flex_core.v', 'flex_loader.v', 'flex_top.v')}
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    source = output / 'source'
    source.mkdir()
    report = dict(schema='identity-readback-rtl-v1', status='running', baseline=BASE,
                  timestamp=datetime.now(timezone.utc).isoformat(), commands=[],
                  limitations=['Functional RTL only; no clock measurement, routed timing or board validation.',
                               'Finite cycle comparison is not formal equivalence.'])
    def record():
        (output / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    def run(argv, label, expected_failure=False):
        argv = list(map(str, argv))
        entry = dict(command=argv, label=label)
        report['commands'].append(entry)
        record()
        result = subprocess.run(argv, cwd=ROOT, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=180)
        log = output / (label + '.log')
        log.write_text(result.stdout)
        entry.update(returncode=result.returncode, log_sha256=sha(log))
        record()
        if bool(result.returncode) != expected_failure:
            raise RuntimeError(label + ' unexpected return code; retained ' + str(log))
        return result.stdout
    try:
        relatives = ['src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v',
                     'experiments/identity_readback/testbench.v',
                     'experiments/identity_readback/run.py', 'tools/reproduction_inputs.py',
                     'experiments/identity_readback/PLAN.md',
                     'experiments/identity_readback/PROTOCOL.md',
                     'experiments/loader_contract/testbench.v',
                     'experiments/hardware_extension/compatibility_tb.v']
        report['source_sha256'] = {p: sha(ROOT / p) for p in relatives}
        for relative in relatives:
            target = source / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, target)
        report['tools'] = {}
        for path in (args.iverilog, args.vvp, args.iverilog.parent.parent / 'libexec/iverilog', args.vvp.parent.parent / 'libexec/vvp'):
            if path.is_file():
                report['tools'][str(path)] = sha(path)
        run([args.iverilog, '-V'], 'iverilog-version')
        rtl = [source / 'src' / name for name in ('flex_core.v', 'flex_loader.v', 'flex_top.v')]
        run([args.iverilog, '-g2012', '-s', 'identity_readback_tb', '-o', output / 'functional.vvp',
             *rtl, source / 'experiments/identity_readback/testbench.v'], 'functional-compile')
        positive = output / 'positive'; positive.mkdir()
        log = run([args.vvp, output / 'functional.vvp', '+OUT_DIR=' + str(positive)], 'functional')
        match = re.search(r'^RESULT cases=(\d+) checks=(\d+) addresses=(\d+) peer_cycles=(\d+)$', log, re.M)
        if not match:
            raise ValueError('missing functional result')
        report['functional'] = dict(zip(('cases', 'checks', 'addresses', 'peer_cycles'), map(int, match.groups())))
        values = decode_uart((positive / 'uart-bits.txt').read_text().strip())
        report['peer_uart'] = dict(frames=len(values), unique_payloads=sorted(set(values)), period_clocks=128)
        negative = output / 'corrupt-load'; negative.mkdir()
        log = run([args.vvp, output / 'functional.vvp', '+OUT_DIR=' + str(negative), '+CORRUPT_LOAD'], 'corrupt-load', True)
        if 'PROGRAM_MISMATCH engine=1 address=73' not in log:
            raise ValueError('corruption control failed for the wrong reason')
        report['corruption_control'] = dict(status='detected', engine=1, address=73, mutated_bit=0)
        # Legacy complete-top comparison includes ACK, status, routes and pads.
        baseline = source / 'baseline'; baseline.mkdir()
        old_rtl = []
        report['baseline_sha256'] = {}
        for name in ('flex_core.v', 'flex_loader.v', 'flex_top.v'):
            original = baseline_inputs[name].decode()
            report['baseline_sha256'][name] = hashlib.sha256(original.encode()).hexdigest()
            renamed = original.replace('tt_um_stephen_ebert_flex', 'baseline_top').replace('flex_loader', 'baseline_loader').replace('flex_core', 'baseline_core')
            path = baseline / name; path.write_text(renamed); old_rtl.append(path)
        bench = (source / 'experiments/loader_contract/testbench.v').read_text()
        insert = '''wire [7:0] baseline_uo, baseline_po, baseline_oe;
    baseline_top reference_dut(.clk(clk), .rst_n(rst_n), .ena(ena),
        .ui_in(ui), .uo_out(baseline_uo), .uio_in(8'hff), .uio_out(baseline_po), .uio_oe(baseline_oe));
    always @(posedge clk) begin #1;
        if ({uo,po,oe} !== {baseline_uo,baseline_po,baseline_oe})
            $fatal(1, "legacy top public cycle divergence");
    end
'''
        bench = bench.replace('    always #25', '    ' + insert + '    always #25', 1)
        legacy_tb = source / 'legacy_top_tb.v'; legacy_tb.write_text(bench)
        run([args.iverilog, '-g2012', '-s', 'loader_contract_tb', '-o', output / 'legacy-top.vvp', *rtl, *old_rtl, legacy_tb], 'legacy-top-compile')
        log = run([args.vvp, output / 'legacy-top.vvp'], 'legacy-top')
        if 'PASS all 10 loader contract cases' not in log:
            raise ValueError('legacy loader case inventory incomplete')
        report['legacy_top_cases'] = 10
        # Existing broad differential harness, extended to include byte operations.
        core_tb = (source / 'experiments/hardware_extension/compatibility_tb.v').read_text()
        core_tb = core_tb.replace('if (!extension_word(word_index)) begin', 'if (1) begin').replace('64764', '65536')
        core_tb = core_tb.replace('frozen_core baseline', 'baseline_core baseline')
        core_tb = core_tb.replace('baseline.pc, baseline.shift_register', 'baseline.accumulator, baseline.pc, baseline.shift_register')
        core_tb = core_tb.replace('candidate.pc, candidate.shift_register', 'candidate.accumulator, candidate.pc, candidate.shift_register')
        core_tb_path = source / 'core_compatibility_tb.v'; core_tb_path.write_text(core_tb)
        run([args.iverilog, '-g2012', '-s', 'compatibility_tb', '-o', output / 'legacy-core.vvp', rtl[0], old_rtl[0], core_tb_path], 'legacy-core-compile')
        log = run([args.vvp, output / 'legacy-core.vvp'], 'legacy-core')
        match = re.search(r'^RESULT decoder_cases=(\d+) randomized_programs=(\d+) boundary_controls=(\d+) compared_cycles=(\d+)$', log, re.M)
        if not match or int(match[1]) != 262144:
            raise ValueError('legacy core case inventory incomplete')
        report['legacy_core'] = dict(zip(('decoder_cases', 'randomized_programs', 'boundary_controls', 'compared_cycles'), map(int, match.groups())))
        if any(sha(ROOT / p) != digest for p, digest in report['source_sha256'].items()):
            raise ValueError('source changed during run')
        report['snapshot_sha256'] = {str(p.relative_to(source)): sha(p) for p in source.rglob('*') if p.is_file()}
        report['status'] = 'passed'
    except BaseException as exc:
        report['status'] = 'failed'
        report['error'] = repr(exc)
        record()
        raise
    record()
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
