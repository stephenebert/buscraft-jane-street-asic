#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fresh, source-bound RTL and routed replay of recovering checksum firmware."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.checksum_recovery import run as base, audit, schedule as stimulus
from experiments.checksum_recovery.program import checksum_recovery_program
from experiments.hardware_extension.firmware import uart_peer

sha, read, save, require = base.sha, base.read, base.save, base.require
PLAN = 'experiments/checksum_recovery_routed/plan.json'
FIXTURE = 'experiments/checksum_recovery/testbench.v'
PHYSICAL_RECORD = 'results/hardware_margin_20261029.json'
RTL = ['src/flex_top.v', 'src/flex_loader.v', 'experiments/hardware_extension/rtl/flex_core.v']


def configurations(quick=False):
    if quick:
        return base.configurations(True)
    original = base.configurations(False)
    result = [dict(c) for c in original if c['suite']=='full' and
              c['clock_hz']==40_000_000 and c['engine']==0 and c['phase_ns']==1]
    result += [dict(c, suite='quick') for c in original if c['suite']=='full' and
               c['clock_hz']==40_000_000 and c['engine']==1 and c['phase_ns']==13]
    result += [dict(c) for c in original if c['length']==9]
    result += [dict(c) for c in original if c['length']==255 and c['algorithm']=='crc8_maxim']
    result += [dict(c) for c in original if c['mutation'] is not None]
    require(len(result)==14 and sum(c['expected_success'] for c in result)==10, 'study inventory differs')
    return result


def execute_case(output, mode, case, compiled, vvp):
    started = time.monotonic()
    folder = output/mode/case['name']; folder.mkdir()
    program = checksum_recovery_program(case['length'], case['algorithm'], case['clock_hz'], case['watchdog_units'])
    words = base.mutated(program.words, case['mutation'])
    uart = uart_peer(256)
    require(len(words)<=128 and len(uart)<=128, 'instruction store overflow')
    for name, image in (('target', words), ('uart', uart)):
        (folder/(name+'.hex')).write_text(''.join('%04x\n'%word for word in image))
    save(folder/'program.json', dict(words=words, labels=program.labels, instruction_set=program.instruction_set,
         mutation=case['mutation'], word_count=len(words), uart_words=len(uart),
         target_sha256=sha(folder/'target.hex'), uart_sha256=sha(folder/'uart.hex')))
    row = dict(configuration=case, program_sha256=sha(folder/'program.json'), captures=[])
    pair = []
    for alone in (False, True):
        dest = folder/('isolated' if alone else 'busy'); dest.mkdir()
        ns = case['watchdog_units']*256*10**9//case['clock_hz']
        events = stimulus.schedule(case['engine'], case['length'], case['algorithm'], ns, case['suite']).write(dest, case['suite'])
        schedule_hash, stimulus_hash = sha(dest/'schedule.json'), sha(dest/'stimulus.dat')
        command = [vvp, compiled, f'+OUT={dest}', f'+PROGRAM={folder/"target.hex"}',
                   f'+UART={folder/"uart.hex"}', f'+STIMULUS={dest/"stimulus.dat"}',
                   f'+ENGINE={case["engine"]}', f'+SPI_WORDS={len(words)}', f'+UART_WORDS={len(uart)}',
                   f'+ALONE={int(alone)}', f'+PHASE={case["phase_ns"]}']
        save(dest/'launch.json', dict(command=list(map(str,command)), configuration=case,
             target_sha256=sha(folder/'target.hex'), uart_sha256=sha(folder/'uart.hex'),
             schedule_sha256=schedule_hash, stimulus_sha256=stimulus_hash,
             vvp_sha256=sha(compiled), alone=alone))
        start = time.monotonic()
        base.invoke(command, dest, 'simulation', timeout=7200)
        save(dest/'elapsed.json', dict(seconds=time.monotonic()-start))
        require(sha(dest/'schedule.json')==schedule_hash and sha(dest/'stimulus.dat')==stimulus_hash,
                'stimulus changed during execution')
        meta = read(dest/'observed.json')
        meta.update(clock_hz=case['clock_hz'], spi_engine=case['engine'],
                    spi_mapping=stimulus.MAPS[case['engine']], uart_pin=stimulus.UART_PINS[case['engine']],
                    phase_ns=case['phase_ns'], alone=alone, algorithm=case['algorithm'], length=case['length'],
                    watchdog_units=case['watchdog_units'], schedule_sha256=schedule_hash,
                    stimulus_sha256=stimulus_hash, suite=case['suite'], duration_ns=events['duration_ns'],
                    plan_sha256=sha(output/mode/'plan.json'), spi_words=len(words), uart_words=len(uart))
        save(dest/'meta.json', meta)
        result = None if alone else audit.audit_run(dest)
        if result is not None:
            save(dest/'audit.json', result)
            row['expectation'] = base.expect_application(result, case)
        row['captures'].append(dict(alone=alone, folder=str(dest.relative_to(output/mode)), audit=result))
        pair.append(dest)
    comparison = audit.compare_uart(pair)
    save(folder/'uart-comparison.json', comparison)
    require(comparison['passed'], 'UART behavior differs: '+str(folder))
    row.update(uart_comparison=comparison, elapsed_seconds=time.monotonic()-started)
    return row


def execute(args):
    from experiments.checksum_recovery_routed import compare
    output = args.output.resolve(); planned = read(output/'planned.json')
    require(planned==configurations(args.quick), 'expanded plan changed')
    binding = base.hardware_binding(read(output/'source-manifest.json'))
    require(read(output/'declaration.json')['hardware_binding'] == binding,
            'declared hardware identities differ')
    physical = read(output/'physical-inputs.json')
    compiled, reports = {}, {}
    for mode in ('rtl', 'gates'):
        root = output/mode; root.mkdir()
        shutil.copyfile(ROOT/'experiments/checksum_recovery/plan.json', root/'plan.json')
        save(root/'planned.json', planned)
        sources = [x['path'] for x in physical['rtl_sources']] if mode=='rtl' else [physical['netlist']['path']]+[x['path'] for x in physical['models']]
        folder = root/'compiled-40000000'; folder.mkdir(); compiled[mode] = folder/'test.vvp'
        command = [args.iverilog, '-g2012']+(['-DFUNCTIONAL'] if mode=='gates' else [])
        command += ['-s','checksum_recovery_tb','-Pchecksum_recovery_tb.CLOCK_PERIOD_PS=25000',
                    '-o',compiled[mode],*sources,physical['fixture']['path']]
        base.invoke(command, folder, 'compile')
        reports[mode] = dict(schema='buscraft-checksum-recovery-execution-v1', status='running',
            engineering_subset=args.quick, application_kind=mode+'-functional', baseline_commit=base.BASELINE,
            hardware_binding=binding,
            candidate_core_sha256=base.CORE, plan_sha256=sha(root/'plan.json'),
            planned_sha256=sha(root/'planned.json'), runs=[])
        save(root/'report.json', reports[mode])
    results = {mode:{} for mode in reports}
    errors = []
    # Independent simulator processes share only immutable input files.
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(execute_case, output, mode, case, compiled[mode], args.vvp):(mode,case)
                   for mode in ('gates','rtl') for case in planned}
        for future in as_completed(futures):
            mode, case = futures[future]
            try:
                row = future.result(); results[mode][case['name']] = row
                print(json.dumps(dict(completed=sum(map(len,results.values())), planned=2*len(planned),
                                      mode=mode, name=case['name'], seconds=row['elapsed_seconds'])), flush=True)
            except Exception as error:
                errors.append(dict(mode=mode, name=case['name'], error=repr(error)))
                print(json.dumps(errors[-1]), flush=True)
            reports[mode]['runs'] = [results[mode][c['name']] for c in planned if c['name'] in results[mode]]
            save(output/mode/'report.json', reports[mode])
    save(output/'execution-errors.json', errors)
    for mode, report in reports.items():
        report['status'] = 'passed' if not errors and len(report['runs'])==len(planned) else 'failed'
        save(output/mode/'report.json', report)
    require(not errors, 'execution failed; see retained execution-errors.json')
    result = compare.compare_matrix(output, planned, quick=args.quick)
    save(output/'comparison.json', result)
    require(result['passed'], 'RTL/routed comparison failed; see comparison.json')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--iverilog', required=True); parser.add_argument('--vvp', required=True)
    parser.add_argument('--netlist', type=Path, required=True)
    parser.add_argument('--cell-model', type=Path, action='append', required=True)
    parser.add_argument('--physical-audit', type=Path, required=True)
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--quick', action='store_true', help='Seven-configuration integration subset only')
    parser.add_argument('--frozen', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    require(1<=args.jobs<=4, 'jobs must be 1 through 4')
    args.iverilog, args.vvp = str(Path(args.iverilog).resolve()), str(Path(args.vvp).resolve())
    if args.frozen:
        execute(args); return
    output = args.output.resolve(); require(not output.exists(), 'use a fresh output directory'); output.mkdir(parents=True)
    plan = read(ROOT/PLAN)
    require(sha(args.netlist)==plan['routed_netlist_sha256'], 'wrong routed netlist')
    require([sha(p) for p in args.cell_model]==plan['cell_model_sha256'], 'wrong cell models or model order')
    require(sha(args.physical_audit)==plan['physical_audit_sha256'], 'wrong physical audit')
    record = read(ROOT/PHYSICAL_RECORD); qualified = read(args.physical_audit)
    require(record['candidate_core_sha256']==qualified['candidate_core_sha256']==base.CORE and
            qualified['status']=='passed' and not qualified['errors'] and
            record['physical_audit_sha256']==sha(args.physical_audit), 'physical binding differs')
    names = set(base.FROZEN)|set(RTL)|{base.RETAINED_CORE,'experiments/hardware_extension/firmware.py',
            'tools/protocol_program.py','tools/hardware_profile.py',PHYSICAL_RECORD}
    for directory in ('checksum_recovery','checksum_recovery_routed'):
        names.update(str(p.relative_to(ROOT)) for p in (ROOT/'experiments'/directory).iterdir()
                     if p.is_file() and p.suffix in ('.py','.v','.json','.md'))
    sources = {name:sha(ROOT/name) for name in sorted(names)}
    binding = base.hardware_binding(sources)
    for name, digest in sources.items():
        dest = output/'source'/name; dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/name,dest); require(sha(dest)==digest, 'source changed while copying')
    save(output/'source-manifest.json',sources)
    def role(path): return dict(path=str(path),sha256=sha(path))
    physical = dict(fixture=role(output/'source'/FIXTURE),rtl_sources=[role(output/'source'/n) for n in RTL],
                    core_sha256=base.CORE,physical_record=role(output/'source'/PHYSICAL_RECORD))
    artifacts = output/'physical'; artifacts.mkdir()
    for label, name, src in [('netlist','netlist.v',args.netlist),('physical_audit','audit.json',args.physical_audit)]:
        shutil.copyfile(src, artifacts/name); physical[label] = role(artifacts/name)
    physical['models'] = []
    for i, src in enumerate(args.cell_model):
        dest = artifacts/('model-%d.v'%i); shutil.copyfile(src,dest); physical['models'].append(role(dest))
    save(output/'physical-inputs.json', physical)
    shutil.copyfile(ROOT/PLAN,output/'plan.json'); save(output/'planned.json',configurations(args.quick))
    tool_paths = [Path(args.iverilog),Path(args.vvp),Path(sys.executable).resolve()]
    for p in tuple(tool_paths):
        native = p.parent.parent/'libexec'/p.name
        if native.is_file(): tool_paths.append(native)
    save(output/'declaration.json',dict(frozen_at=datetime.now(timezone.utc).isoformat(),
        working_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        hardware_binding=binding,
        source_manifest_sha256=sha(output/'source-manifest.json'),physical_inputs_sha256=sha(output/'physical-inputs.json'),
        plan_sha256=sha(output/'plan.json'),planned_sha256=sha(output/'planned.json'),
        tool_sha256={str(p):sha(p) for p in tool_paths},jobs=args.jobs,
        limits=plan['coverage_limits'],sdf_annotation=False))
    command = [sys.executable,'-I','-B',output/'source/experiments/checksum_recovery_routed/run.py',
        '--frozen','--output',output,'--iverilog',args.iverilog,'--vvp',args.vvp,
        '--netlist',physical['netlist']['path'],'--physical-audit',physical['physical_audit']['path'],
        '--jobs',str(args.jobs)]
    for model in physical['models']: command += ['--cell-model',model['path']]
    if args.quick: command.append('--quick')
    base.invoke(command,output,'execution',timeout=43200)
    for name,digest in sources.items():
        require(sha(ROOT/name)==sha(output/'source'/name)==digest, 'source changed during execution: '+name)
    for entry in [physical['netlist'],physical['physical_audit'],*physical['models']]:
        require(sha(entry['path'])==entry['sha256'], 'physical input changed during execution')
    save(output/'source-check.json',dict(status='passed',source_files=len(sources),physical_inputs_unchanged=True))
    print(json.dumps(dict(status='passed',output=str(output))),flush=True)


if __name__=='__main__': main()
