#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay declared line delays on unchanged flex-v3 RTL and routed cells."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import time

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from experiments.board_envelope.run import stimulus, delays
from experiments.transaction_lifetime.program import firmware
from experiments.spi_recovery.run_routed import bind_physical, BINDING_FILES
from tools.uart_program import uart_program
from experiments.flex_board_envelope import audit as independent_observer


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def invoke(command, log):
    start = time.monotonic()
    with log.open('x') as stream:
        result = subprocess.run(list(map(str, command)), stdout=stream,
                                stderr=subprocess.STDOUT, timeout=600)
    record = dict(command=list(map(str, command)), returncode=result.returncode,
                  seconds=time.monotonic()-start, log_sha256=sha(log))
    if result.returncode:
        save(log.with_suffix('.failure.json'), record)
        raise RuntimeError(str(log))
    return record


def run(args):
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    plan = json.loads((HERE/'plan.json').read_text())
    for name in ['src/flex_core.v','src/flex_loader.v','src/flex_top.v']:
        assert (ROOT/name).read_bytes() == subprocess.check_output(['git','show','39baefd6d366a2acd9d109141b951e8599530738:'+name],cwd=ROOT), 'Frozen RTL changed: '+name
    assert sha(HERE/'plan.json') == json.loads((HERE/'plan-freeze.json').read_text())['plan_sha256']
    names = {str(path.relative_to(ROOT)) for path in HERE.iterdir() if path.is_file()}
    # Snapshot every imported project dependency, including transitive imports.
    for module in list(sys.modules.values()):
        file = getattr(module, '__file__', None)
        if file:
            try:
                relative = Path(file).resolve().relative_to(ROOT)
            except ValueError:
                continue
            if relative.suffix == '.py':
                names.add(str(relative))
    names.update(BINDING_FILES)
    names.update(['src/flex_core.v','src/flex_loader.v','src/flex_top.v','LICENSE','NOTICE',
                  'experiments/repair_routed/physical_inputs/LICENSE-IHP'])
    manifest = {}
    for name in sorted(names):
        target = output/'source'/name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT/name, target)
        manifest[name] = sha(target)
    save(output/'source-manifest.json', manifest)
    archive = ROOT/'results/spi_recovery_routed_evidence.tar.gz'
    retained = output/'retained'
    retained.mkdir()
    with tarfile.open(archive) as handle:
        entries = [m for m in handle.getmembers() if m.isfile() and m.name.startswith('full/physical/')]
        assert entries and all('..' not in Path(m.name).parts for m in entries)
        handle.extractall(retained, members=entries)
    physical = retained/'full/physical'
    binding, netlist, models = bind_physical(output,
        physical/'tt_um_stephen_ebert_flex.nl.v', physical/'pdk')
    binding['retained_archive_sha256'] = sha(archive)
    save(output/'physical-binding.json', binding)
    tools = {}
    for tool in [args.iverilog, args.vvp, Path(sys.executable)]:
        tools[str(tool.resolve())] = sha(tool.resolve())
        actual = tool.parent.parent/'libexec'/tool.name
        if actual.is_file(): tools[str(actual.resolve())] = sha(actual)
    save(output/'tool-hashes.json', tools)
    for tool in [args.iverilog, args.vvp]:
        invoke([tool, '-V'], output/(tool.name+'-version.log'))
    trigger = list(firmware(plan['recipe']).words)
    uart = uart_program(bytes.fromhex(plan['uart_payload_hex']), plan['uart_period_clocks'], 'flex-v3')
    uart[-1] = 0x3001  # Repeat the real public UART program without releasing P0.
    assert len(trigger) == 64 and len(uart) == 101
    save(output/'programs.json', dict(trigger=trigger, uart=uart))
    for name, words in [('trigger', trigger), ('uart', uart)]:
        (output/(name+'.hex')).write_text(''.join(f'{word:04x}\n' for word in words))
    specs = [stimulus(plan, history, phase) for history in plan['histories'] for phase in plan['phases_ps']]
    save(output/'stimuli.json', specs)
    for spec in specs:
        previous = 0
        records = []
        for stamp, value in spec['events'][1:]:
            records.append(f'{stamp-previous} {value}\n'); previous = stamp
        records.append(f'{spec["duration_ps"]-previous} 3\n')
        (output/(spec['id']+'.dat')).write_text(''.join(records))
    compilations = []
    binaries = {}
    for profile in plan['profiles']:
        d = delays(profile)
        replacements = {'GPIO_DELAY':profile['output_ps']+plan['mcp_gpio_delay_ps']}
        for pin, prefix in [('sda','SDA'),('scl','SCL')]:
            replacements.update({prefix+'_AR':d[pin]['asic_rise_ps'],prefix+'_AF':d[pin]['asic_fall_ps'],
                                 prefix+'_MR':d[pin]['mcp_rise_ps'],prefix+'_MF':d[pin]['mcp_fall_ps']})
        text = (output/'source/experiments/flex_board_envelope/testbench.v').read_text()
        for key, value in replacements.items(): text = text.replace(key,str(value))
        for kind in plan['implementations']:
            folder = output/(profile['id']+'-'+kind)
            folder.mkdir()
            (folder/'bench.v').write_text(text)
            files = ([output/'source/src'/name for name in ['flex_core.v','flex_loader.v','flex_top.v']]
                     if kind == 'rtl' else [*models,netlist])
            flags = [] if kind == 'rtl' else ['-DFUNCTIONAL','-DSIM']
            binary = folder/'simulation.vvp'
            command = [args.iverilog,'-g2012',*flags,'-s','flex_board_tb','-o',binary,folder/'bench.v',*files]
            receipt = invoke(command,folder/'compile.log')
            receipt.update(profile=profile['id'],implementation=kind,bench_sha256=sha(folder/'bench.v'),binary_sha256=sha(binary))
            compilations.append(receipt);binaries[(profile['id'],kind)]=binary
            save(output/'compilations.json',compilations)
    tasks = [(p,k,e,s,a) for p in plan['profiles'] for k in plan['implementations']
             for e in plan['engines'] for s in specs for a in (False,True)]
    def execute(item):
        profile,kind,engine,spec,alone = item
        folder = binaries[(profile['id'],kind)].parent/('e'+str(engine)+'-'+spec['id']+('-alone' if alone else ''))
        folder.mkdir()
        save(folder/'case.json',dict(profile=profile['id'],implementation=kind,engine=engine,alone=alone,stimulus=spec['id']))
        receipt = invoke([args.vvp,binaries[(profile['id'],kind)],'+OUT='+str(folder),
                          '+STIMULUS='+str(output/(spec['id']+'.dat')),
                          '+ENGINE='+str(engine),'+ALONE='+str(int(alone))],folder/'simulation.log')
        assert (folder/'simulation.log').read_text().splitlines().count('COMPLETE') == 1
        receipt.update(directory=str(folder.relative_to(output)),trace_sha256=sha(folder/'trace.csv'),observed_sha256=sha(folder/'observed.json'))
        save(folder/'execution.json',receipt)
        return receipt
    executions = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(execute,item) for item in tasks]
        for future in as_completed(futures):
            executions.append(future.result())
            save(output/'executions.json',executions)
            print('Completed',len(executions),'/',len(tasks),flush=True)
    assert all(sha(ROOT/name)==digest for name,digest in manifest.items())
    save(output/'execution-summary.json',dict(status='executed',main_histories=72,uart_references=72,
         sources_unchanged=True,git_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()))


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--iverilog',type=Path,default=Path('/opt/oss-cad-suite/bin/iverilog'))
    parser.add_argument('--vvp',type=Path,default=Path('/opt/oss-cad-suite/bin/vvp'))
    parser.add_argument('--jobs',type=int,default=4)
    args=parser.parse_args()
    try:
        run(args)
    except BaseException as error:
        if args.output.is_dir():save(args.output/'failed-attempt.json',dict(status='failed_or_interrupted',error=repr(error)))
        raise
