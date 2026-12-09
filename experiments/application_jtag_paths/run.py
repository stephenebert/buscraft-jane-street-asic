#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the JTAG host workflow from each modeled TAP state."""
import argparse
import csv
import hashlib
import importlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def derive(tap, bench):
    """Change only fixture initial state and the host's reset clock count."""
    anchor = ' reg bypass=0, output_bit=0, output_enable=0;'
    require(tap.count(anchor) == 1, 'Unexpected TAP source')
    tap = tap.replace(anchor, anchor + '''
 integer initial_state;
 initial begin
  if(!$value$plusargs("INITIAL_STATE=%d",initial_state))$fatal(1,"INITIAL_STATE required");
  if(initial_state<0 || initial_state>15)$fatal(1,"initial state out of range");
  state=initial_state[3:0];instruction=15;ir=10;dr=32'hc95a1234;bypass=1;
 end''')
    anchor = ' integer trace_fd,rx_fd,i,corrupt,bad_path;'
    require(bench.count(anchor) == 1, 'Unexpected testbench declaration')
    bench = bench.replace(anchor, anchor + '\n integer reset_clocks;')
    anchor = '  peer=1-engine;base=engine*4;uart_pin=peer*4;'
    require(bench.count(anchor) == 1, 'Unexpected initialization')
    bench = bench.replace(anchor, '''  if(!$value$plusargs("RESET_CLOCKS=%d",reset_clocks))$fatal(1,"RESET_CLOCKS required");
  if(reset_clocks<1 || reset_clocks>5)$fatal(1,"reset clocks out of range");
''' + anchor)
    anchor = "  block(tms_pc,5,8'h1f,0); // Test-Logic-Reset"
    require(bench.count(anchor) == 1, 'Unexpected reset sequence')
    return tap, bench.replace(anchor, "  block(tms_pc,reset_clocks,8'h1f,0); // Host reset sequence")



def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--iverilog', required=True)
    ap.add_argument('--vvp', required=True)
    args = ap.parse_args()
    output = args.output.resolve()
    require(not output.exists(), 'Choose a fresh output directory')
    output.mkdir(parents=True)
    report = {'schema': 'buscraft-jtag-application-result-v1', 'status': 'running', 'cases': [], 'controls': []}
    try:
        plan_hash = (HERE / 'plan.sha256').read_text().strip()
        require(sha(HERE / 'plan.json') == plan_hash, 'Plan changed')
        plan = json.loads((HERE / 'plan.json').read_text())
        sys.path.insert(0, str(ROOT))
        old_run = importlib.import_module('experiments.jtag_flex.run')
        sources = list(old_run.SOURCES) + [str(p.relative_to(ROOT)) for p in sorted(HERE.iterdir()) if p.is_file()]
        for relative in sources:
            dest = output / 'source' / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, dest)
        manifest = {p: sha(output / 'source' / p) for p in sources}
        require(all(manifest[p] == v for p, v in old_run.BASELINE_HASHES.items()), 'Frozen RTL changed')
        write(output / 'source-manifest.json', manifest)
        addendum_hash = (HERE / 'addendum.sha256').read_text().strip()
        require(sha(HERE / 'addendum.json') == addendum_hash, 'Addendum changed')
        require(json.loads((HERE / 'addendum.json').read_text())['original_plan_sha256'] == plan_hash, 'Addendum plan binding differs')
        report.update(plan_sha256=plan_hash, addendum_sha256=addendum_hash,
                      baseline=plan['baseline'], source_sha256=manifest)
        fixture = output / 'fixture'; fixture.mkdir()
        tap, bench = derive((output / 'source/experiments/jtag_flex/tap.v').read_text(),
                            (output / 'source/experiments/jtag_flex/testbench.v').read_text())
        (fixture / 'tap.v').write_text(tap); (fixture / 'testbench.v').write_text(bench)
        report['derived_fixture_sha256'] = {p.name: sha(p) for p in fixture.iterdir()}
        program = importlib.import_module('experiments.jtag_flex.program').program()
        uart = importlib.import_module('tools.uart_program').uart_program(b'JG', 64, 'flex-v3')
        uart[-1] = 0x3001
        for name, words in [('jtag', program.words), ('uart', uart)]:
            (output / (name + '.hex')).write_text(''.join(f'{w:04x}\n' for w in words))
        report['programs'] = {name: sha(output / (name + '.hex')) for name in ['jtag', 'uart']}
        report['tools'] = {}
        for name in [args.iverilog, args.vvp, sys.executable]:
            path = Path(name).resolve(); report['tools'][str(path)] = sha(path)
            native = path.parent.parent / 'libexec' / path.name
            if native.is_file(): report['tools'][str(native)] = sha(native)
        old_run.invoke([args.iverilog, '-V'], output, 'iverilog-version')
        old_run.invoke([args.vvp, '-V'], output, 'vvp-version')
        old_run.invoke([args.iverilog, '-g2012', '-s', 'jtag_flex_tb', '-o', output / 'test.vvp',
                        *[output / 'source' / x for x in old_run.BASELINE_HASHES], fixture / 'tap.v', fixture / 'testbench.v'], output, 'compile')
        decoder = importlib.import_module('experiments.application_jtag_paths.audit')
        for engine in plan['engines']:
            for initial, negative in [(state, False) for state in plan['initial_states']] + [(plan['negative_initial_state'], True)]:
                count = plan['negative_reset_clocks'] if negative else plan['positive_reset_clocks']
                folder = output / f"engine-{engine}-state-{initial}-reset-{count}"
                folder.mkdir()
                command = [args.vvp, output / 'test.vvp', f'+OUT={folder}', f'+PROGRAM={output / "jtag.hex"}',
                           f'+UART={output / "uart.hex"}', f'+ENGINE={engine}', f'+WORDS={len(program.words)}',
                           f'+UART_WORDS={len(uart)}', f'+TMS_PC={program.labels["tms"]}',
                           f'+DATA_PC={program.labels["data"]}', f'+LAST_PC={program.labels["last"]}',
                           f'+IDCODE={plan["idcode"]}', f'+BYPASS={plan["bypass"]}', '+CORRUPT=0', '+BAD_PATH=0',
                           f'+INITIAL_STATE={initial}', f'+RESET_CLOCKS={count}']
                old_run.invoke(command, folder, 'simulation')
                audit = decoder.audit(folder, engine, initial, count, plan)
                write(folder / 'audit.json', audit)
                result = {'engine': engine, 'initial_state': initial, 'reset_clocks': count, 'audit': audit,
                          'pins_sha256': sha(folder / 'pins.csv'), 'readback_sha256': sha(folder / 'readback.csv'),
                          'simulation_log_sha256': sha(folder / 'simulation.log')}
                report['controls' if negative else 'cases'].append(result)
                write(output / 'result.json', report)
                if negative:
                    require(audit['status'] == 'failed' and 'IDCODE host readback differs' in audit['errors'],
                            'Short-reset control did not expose wrong application readback')
                else:
                    require(audit['status'] == 'passed', str(audit['errors']))
        require(len(report['cases']) == 32 and len(report['controls']) == 2, 'Missing declared cases')
        require(all(sha(ROOT / p) == v for p, v in manifest.items()), 'Source changed during execution')
        report['status'] = 'passed'
    except Exception as exc:
        report.update(status='failed', error=str(exc))
        raise
    finally:
        write(output / 'result.json', report)
    print(json.dumps({'status': report['status'], 'positive_cases': len(report['cases']), 'controls': len(report['controls'])}))


if __name__ == '__main__':
    main()
