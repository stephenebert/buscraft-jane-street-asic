#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the unchanged STOP/CLEAR staging contract through public ports."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--iverilog', default=shutil.which('iverilog'))
    parser.add_argument('--vvp', default=shutil.which('vvp'))
    args = parser.parse_args()
    if not args.iverilog or not args.vvp:
        parser.error('installed Icarus iverilog and vvp are required')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    sources = ['src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v',
               'experiments/loader_contract/testbench.v']
    compile_command = [args.iverilog, '-g2012', '-s', 'loader_contract_tb',
                       '-o', str(output / 'test.vvp')] + [str(ROOT / p) for p in sources]
    commands = [compile_command, [args.vvp, str(output / 'test.vvp')]]
    logs = []
    for command, name in zip(commands, ['compile.log', 'simulation.log']):
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
        log = result.stdout + result.stderr
        (output / name).write_text(log)
        if result.returncode:
            raise RuntimeError('command failed; see ' + str(output / name))
        logs.append(log)
    cases = re.findall(r'^PASS engine=([01]) (\w+)$', logs[1], re.M)
    if len(cases) != 10 or len(set(cases)) != 10 or 'PASS all 10 loader contract cases' not in logs[1]:
        raise RuntimeError('incomplete loader contract results')
    hashes = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
              for name in sources + ['experiments/loader_contract/run.py']}
    result = {'schema': 'loader-contract-v1', 'status': 'passed',
              'cases': [{'engine': int(engine), 'case': case} for engine, case in cases],
              'source_sha256': hashes, 'commands': commands,
              'scope': 'Fresh functional RTL simulation through public ports; no SDF or hardware measurements.'}
    (output / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
