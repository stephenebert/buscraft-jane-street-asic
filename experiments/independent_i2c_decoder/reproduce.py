#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the pinned external decoder and repeat the retained-trace comparison."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def logged(command, path):
    with path.open('w') as output:
        result = subprocess.run(command, stdout=output, stderr=subprocess.STDOUT)
    if result.returncode:
        print(path.read_text()[-5000:], file=sys.stderr)
        raise RuntimeError('command failed; see '+str(path))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--no-cache', action='store_true', help='reinstall pinned packages instead of reusing build layers')
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error('use a new output directory')
    output.mkdir(parents=True)
    try:
        ready = subprocess.run(['docker','info'], capture_output=True, text=True)
        if ready.returncode:
            raise RuntimeError('Docker engine is not ready. Start Docker Desktop and retry in a new output directory.\n'+ready.stderr)
        dockerfile = ROOT/'experiments/independent_i2c_decoder/Dockerfile'
        tag = 'protocol-independent-i2c:'+hashlib.sha256(dockerfile.read_bytes()).hexdigest()[:16]
        command = ['docker','build','--pull','--progress=plain','-t',tag,'-f',str(dockerfile)]
        if args.no_cache:
            command.append('--no-cache')
        command.append(str(dockerfile.parent))
        logged(command,output/'build.log')
        image = subprocess.check_output(['docker','image','inspect',tag],text=True)
        (output/'image.json').write_text(image)
        image_id=json.loads(image)[0]['Id']
        command=['docker','run','--rm','--read-only','--network','none','--cpus','2','--memory','1g',
                 '--tmpfs','/tmp','-v',str(ROOT)+':/src:ro','-v',str(output)+':/out',image_id,
                 'python3','experiments/independent_i2c_decoder/run.py','--output','/out/run']
        logged(command,output/'run.log')
        result=json.loads((output/'run/summary.json').read_text())
        print(json.dumps({key:result[key] for key in ('status','cases','matched','frames','events')}))
        print('Full result: '+str(output/'run/summary.json'))
        return 0 if result['status']=='passed' else 1
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        (output/'error.txt').write_text(str(error)+'\n')
        print(str(error),file=sys.stderr)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
