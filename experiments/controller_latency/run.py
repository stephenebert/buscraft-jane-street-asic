# SPDX-License-Identifier: Apache-2.0
"""Profile one modeled board-speed setting without changing deployed sources."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from experiments.controller_latency.candidate_guard import check_candidate

ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--runtime', required=True, type=Path)
    parser.add_argument('--heap', default='128K')
    parser.add_argument('--api-cost-ns', type=int, choices=(50, 250, 1000), default=250)
    parser.add_argument('--wait-floor-us', type=int, choices=(1, 2), default=2)
    parser.add_argument('--initial-phase-ns', type=int, choices=(0, 25), default=0)
    parser.add_argument('--host-wait-us', type=int, choices=(0, 1000, 10000), default=0)
    parser.add_argument('--mcp-only', action='store_true')
    args = parser.parse_args()
    candidate_guard = check_candidate(ROOT)
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    (out/'candidate-guard.json').write_text(json.dumps(candidate_guard, indent=2)+'\n')
    runtime = args.runtime.resolve()
    if not runtime.is_file():
        parser.error('runtime does not exist')
    from experiments.transaction_lifetime.program import firmware
    from experiments.max31855.program import assembled_program
    from tools.uart_program import uart_program
    recipe = dict(id='physical', address=32, pointer=14, data_byte=1,
                  fall_in_byte=3, output_pin=2, output_level=1)
    mcp = list(firmware(recipe).words)
    uart = list(uart_program(b'BC', 128, 'flex-v3'))
    uart[-1] = 0x3001
    cases = [dict(name='mcp_watchdog_64', words=mcp, arm=True,
                  interpretation='Actual 64-word MCP watchdog trigger; arm and selected I2C input must produce P2 event.')]
    if not args.mcp_only:
        cases = [dict(name='upload_%d' % count, words=[0x3000]*count,
                      arm=False, interpretation='Upload-only length probe; no firmware execution claim.')
                 for count in (1, 16)] + [
            dict(name='max31855_upload_53', words=list(assembled_program(0x01941400).words),
                 arm=False, interpretation='Actual MAX31855 room-temperature image; upload only, no SPI execution in this study.'),
            cases[0],
            dict(name='upload_128', words=[0x3000]*128, arm=False,
                 interpretation='Upload-only capacity probe; no firmware execution claim.')]
    assert len(mcp) == 64
    payload = dict(cases=cases, uart_words=uart,
                   api_cost_ns=args.api_cost_ns, wait_floor_us=args.wait_floor_us,
                   initial_phase_ns=args.initial_phase_ns, host_wait_us=args.host_wait_us)
    (out/'payload.json').write_text(json.dumps(payload, indent=2)+'\n')
    paths = [ROOT/'demo/asic-startup/startup.py']
    paths += [ROOT/'docs/controller-latency-plan.md']
    paths += list((ROOT/'demo/asic-bringup').glob('*.py'))
    paths += list((ROOT/'experiments/micropython_controller').glob('*.py'))
    paths += list((ROOT/'experiments/controller_latency').glob('*.py'))
    paths += [ROOT/p for p in (
        'src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v',
        'experiments/continuous_board/tb.v', 'experiments/transaction_lifetime/program.py',
        'experiments/robust_trigger/program.py', 'experiments/max31855/program.py',
        'tools/uart_program.py', 'tools/protocol_program.py', 'tools/hardware_profile.py')]
    hashes = {str(path.relative_to(ROOT)): sha(path) for path in paths}
    for path in paths:
        destination = out/'source'/path.relative_to(ROOT)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
    (out/'sources.json').write_text(json.dumps(hashes, indent=2)+'\n')
    client = [str(runtime)]
    if 'micropython' in runtime.name:
        client += ['-X', 'heapsize='+args.heap]
    client += [str(ROOT/'experiments/controller_latency/client.py')]
    rtl = ['src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v',
           'experiments/continuous_board/tb.v']
    (out/'Makefile').write_text('\n'.join([
        'SIM = icarus', 'TOPLEVEL_LANG = verilog', 'TOPLEVEL = tb',
        'COCOTB_TEST_MODULES = experiments.controller_latency.bench',
        'COMPILE_ARGS += -g2012 -DDESIGN_TOP=tt_um_stephen_ebert_flex',
        'VERILOG_SOURCES = '+' '.join(str(ROOT/p) for p in rtl),
        'include $(shell cocotb-config --makefiles)/Makefile.sim', '']))
    command = ['make', '-C', str(out), 'sim', 'PYTHON='+sys.executable,
               'SIM_BUILD='+str(out/'sim_build'),
               'COCOTB_RESULTS_FILE='+str(out/'results.xml'),
               'CMD=/opt/oss-cad-suite/bin/iverilog',
               'ICARUS_BIN_DIR=/opt/reviewer/icarus-bin']
    env = dict(os.environ, PYTHONPATH=str(ROOT), BOARD_OUTPUT=str(out),
               CLIENT_COMMAND=json.dumps(client), PAYLOAD=str(out/'payload.json'),
               API_COST_NS=str(args.api_cost_ns), INITIAL_PHASE_NS=str(args.initial_phase_ns),
               COCOTB_RANDOM_SEED='20261018')
    began = time.perf_counter()
    with (out/'simulation.log').open('w') as log:
        result = subprocess.run(command, cwd=ROOT, env=env, stdout=log,
                                stderr=subprocess.STDOUT, timeout=900)
    elapsed = time.perf_counter()-began
    unchanged = all(sha(ROOT/name) == digest for name, digest in hashes.items())
    tests = list(ET.parse(out/'results.xml').iter('testcase')) if (out/'results.xml').exists() else []
    passed = (result.returncode == 0 and len(tests) == 1 and unchanged and
              all(tests[0].find(kind) is None for kind in ('failure', 'error', 'skipped')))
    report = dict(status='passed' if passed else 'failed', exit=result.returncode,
        sources_unchanged=unchanged, runtime=str(runtime), runtime_sha256=sha(runtime),
        client_command=client, heap=args.heap, command=command,
        wall_seconds_including_compile=elapsed,
        settings={key: value for key, value in payload.items() if key not in ('cases', 'uart_words')})
    (out/'execution.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report))
    if not passed:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
