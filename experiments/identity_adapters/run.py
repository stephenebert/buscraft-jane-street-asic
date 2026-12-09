#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Source-bound adapter test with actual RTL and cached offline MicroPython."""
import argparse
import hashlib
import json
from pathlib import Path
import select
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.reproduction_inputs import executable, revision_rtl
from experiments.identity_host.run import RTL, BASE
from experiments.identity_micropython.run import IMAGE, RUNTIME_SHA
FROZEN = '39baefd6d366a2acd9d109141b951e8599530738'


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def execute(command, binary, output, source, simulator):
    output.mkdir()
    rtl = RTL(simulator, binary, output)
    child = subprocess.Popen(command, cwd=source, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=(output/'client-stderr.log').open('w'), text=True, bufsize=1)
    log = (output/'rpc.jsonl').open('w')
    stats = dict(starts=0, writes=0, corruptions=0)
    request = 0; low = high = 0; previous = None; corrupt = False
    began = time.monotonic()
    try:
        while True:
            if time.monotonic() - began > 600: raise TimeoutError('adapter client exceeded 600 seconds')
            if not select.select([child.stdout], [], [], 30)[0]: raise TimeoutError('adapter client response timeout')
            line = child.stdout.readline()
            if not line: raise RuntimeError('adapter client exited before result: '+str(child.poll()))
            record = json.loads(line)
            if 'result' in record:
                child.stdin.close(); child.wait(timeout=10)
                if child.returncode: raise RuntimeError('adapter client exit '+str(child.returncode))
                result = dict(record['result'], stats=stats, command=list(map(str, command)),
                              elapsed_seconds=time.monotonic()-began)
                (output/'result.json').write_text(json.dumps(result, indent=2)+'\n')
                return result
            op, value = record['op'], record['value']
            if op == 'stats': result = dict(stats)
            elif op == 'corrupt': corrupt = bool(value); result = None
            else:
                if op == 5 and not value:
                    request = low = high = 0; previous = None
                if op == 0:
                    transport, nibble = (value >> 1) & 3, value >> 4
                    toggle = (value & 1) != request
                    # Corrupt one low payload nibble after an address-zero command.
                    # Both stable setup and REQ toggle carry the same altered byte.
                    if corrupt and transport == 0 and previous == (0, 0):
                        value ^= 16
                        if toggle: corrupt = False; stats['corruptions'] += 1
                    if toggle:
                        request = value & 1
                        if transport == 0: low = value >> 4
                        elif transport == 1: high = value >> 4
                        elif transport == 2:
                            byte = low | (high << 4)
                            if nibble == 3 and byte == 1: stats['starts'] += 1
                            if nibble in (1, 2) or (nibble == 3 and byte == 2): stats['writes'] += 1
                            previous = (nibble, byte)
                result = rtl.call(op, value)
            response = dict(value=result)
            log.write(json.dumps(dict(request=record, actual_value=value, response=response))+'\n')
            child.stdin.write(json.dumps(response)+'\n'); child.stdin.flush()
    finally:
        if child.poll() is None: child.kill(); child.wait()
        log.close(); rtl.close()


def main():
    p = argparse.ArgumentParser(); p.add_argument('--output', type=Path, required=True)
    p.add_argument('--skip-micropython', action='store_true')
    p.add_argument('--runtime', type=Path, help='Pinned Linux MicroPython binary; required unless --skip-micropython')
    p.add_argument('--iverilog', default='iverilog');p.add_argument('--vvp', default='vvp')
    p.add_argument('--docker', default='docker')
    args = p.parse_args()
    compiler, simulator = executable(args.iverilog), executable(args.vvp)
    if not args.skip_micropython:
        if args.runtime is None or not args.runtime.is_file():
            p.error('pass --runtime with the pinned Linux MicroPython binary, or --skip-micropython')
        args.runtime = args.runtime.resolve()
        args.docker = str(executable(args.docker))
    baseline_inputs = {revision: {name: revision_rtl(ROOT, revision, name)
                       for name in ('flex_core.v', 'flex_loader.v', 'flex_top.v')} for revision in (BASE, FROZEN)}
    out = args.output.resolve(); out.mkdir(parents=True, exist_ok=False)
    src = out/'source'; src.mkdir()
    names = ['src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v',
             'demo/asic-startup/startup.py', 'demo/asic-bringup/loader.py',
             'demo/asic-bringup/continuous.py', 'demo/asic-bringup/clock_profiles.py',
             'demo/asic-bringup/hardware_identity.py', 'demo/asic-bringup/diagnostic_host.py', 'demo/asic-bringup/flex_host.py',
             'demo/asic-bringup/routing_host.py', 'experiments/linux_host_bridge/host.py',
             'experiments/identity_adapters/client.py', 'experiments/identity_adapters/bridge.v',
             'experiments/identity_adapters/run.py', 'experiments/identity_adapters/PLAN.md',
             'experiments/identity_host/run.py', 'experiments/identity_micropython/run.py',
             'tools/diagnostic_upload.py', 'tools/program_upload.py',
             'tools/protocol_program.py', 'tools/hardware_profile.py', 'tools/reproduction_inputs.py',
             'test/test_controller_diagnostic.py', 'test/test_linux_host_diagnostic.py']
    report = dict(schema='identity-production-adapters-v1', status='running',
                  sources={n: sha(ROOT/n) for n in names},
                  tools={str(path): sha(path) for path in (compiler, simulator,
                         compiler.parent.parent/'libexec/iverilog', simulator.parent.parent/'libexec/vvp')
                         if path.is_file()},
                  scope='Actual production board adapter methods with SDK-shaped facade and public-pin RTL. No SDK internals, physical board, electrical, wall-clock upload latency or PWM qualification.')
    try:
        for n in names:
            dest = src/n; dest.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(ROOT/n, dest)
        binaries = {}
        for label in ('candidate', 'baseline', 'frozen'):
            rtl_dir = src/'src'
            if label != 'candidate':
                revision = BASE if label == 'baseline' else FROZEN
                rtl_dir = src/label; rtl_dir.mkdir()
                for f in ('flex_core.v','flex_loader.v','flex_top.v'):
                    (rtl_dir/f).write_bytes(baseline_inputs[revision][f])
                report[label+'_sources'] = dict(revision=revision, sha256={f.name: sha(f) for f in rtl_dir.iterdir()})
            binary = out/(label+'.vvp'); binaries[label] = binary
            command = [str(compiler), '-g2012', '-s', 'identity_adapter_bridge', '-o', str(binary),
                       *(str(rtl_dir/f) for f in ('flex_core.v','flex_loader.v','flex_top.v')),
                       str(src/'experiments/identity_adapters/bridge.v')]
            compiled = subprocess.run(command, capture_output=True, text=True)
            (out/(label+'-compile.log')).write_text(compiled.stdout+compiled.stderr)
            if compiled.returncode: raise RuntimeError(label+' compile failed')
        client = 'experiments/identity_adapters/client.py'
        report['cpython'] = execute([sys.executable, '-u', client], binaries['candidate'], out/'cpython', src, simulator)
        report['baseline'] = execute([sys.executable, '-u', client, 'old'], binaries['baseline'], out/'baseline', src, simulator)
        report['frozen'] = execute([sys.executable, '-u', client, 'old'], binaries['frozen'], out/'frozen', src, simulator)
        if not args.skip_micropython:
            if sha(args.runtime) != RUNTIME_SHA: raise RuntimeError('cached MicroPython changed')
            report['micropython_runtime'] = dict(image=IMAGE, binary_sha256=RUNTIME_SHA, heap_bytes=131072)
            docker = [args.docker,'run','--rm','-i','--network','none','--read-only',
                      '--mount','type=bind,src='+str(src)+',dst=/case,readonly',
                      '--mount','type=bind,src='+str(args.runtime)+',dst=/micropython,readonly',
                      '--workdir','/case',IMAGE,'/micropython','-X','heapsize=128K',client]
            report['micropython'] = execute(docker, binaries['candidate'], out/'micropython', src, simulator)
            for key in ('cases','stats'):
                if report['micropython'][key] != report['cpython'][key]: raise RuntimeError('runtime differs: '+key)
        if any(sha(ROOT/n) != digest for n,digest in report['sources'].items()): raise RuntimeError('source changed during run')
        report['artifacts'] = {str(f.relative_to(out)): sha(f) for f in out.rglob('*') if f.is_file()}
        report['status'] = 'passed'
    except BaseException as error:
        report['status'] = 'failed'; report['error'] = repr(error); raise
    finally:
        (out/'result.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(dict(status=report['status'], cases={k:len(report[k]['cases']) for k in ('cpython','baseline','frozen','micropython') if k in report})))


if __name__ == '__main__': main()
