# SPDX-License-Identifier: Apache-2.0
"""Three fresh full-kernel guests with current MCP output-only pin setup.

This reuses the earlier functional time-domain coupling, not the new physical
host module. It must not be described as a Pi or real-time simulation.
"""
import argparse
import concurrent.futures
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.linux_integration.run import case_run


def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p, v): p.write_text(json.dumps(v, indent=2) + '\n')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--guest', type=Path, required=True)
    p.add_argument('--fixture', type=Path, required=True)
    args = p.parse_args()
    output = args.output.resolve(); output.mkdir(parents=True, exist_ok=False)
    sources = [*ROOT.joinpath('experiments/linux_integration').glob('*.py'),
               *ROOT.joinpath('experiments/linux_integration').glob('*.c'),
               *ROOT.joinpath('experiments/linux_integration').glob('*.h'),
               *ROOT.joinpath('experiments/linux_physical_profile').glob('*.py'),
               ROOT/'experiments/linux_physical_profile/outputs.c',
               ROOT/'experiments/transaction_lifetime/program.py',
               ROOT/'src/project.v', ROOT/'src/programmable_output.v']
    manifest = {str(x.relative_to(ROOT)): sha(x) for x in sources}
    save(output/'source-manifest.json', manifest)
    for name in manifest:
        destination = output/'sources'/name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT/name, destination)
    save(output/'plan.json', dict(declared_before_execution=True,
        variants=['old', 'race_fix', 'complete_fix'], condition='late',
        mcp_iodir=0x7f7f, mcp_olat=0, mcp_iocon=8,
        expected_events=[0, 0, 1], expected_post_read=[True, False, True],
        limitation='Functional QEMU/RTL coupling; CPU/IPC waits do not advance chip time.'))
    results=[]
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            jobs=[pool.submit(case_run, output, v, 'late', args.fixture.resolve(),
                              args.guest.resolve(), 180) for v in ['old','race_fix','complete_fix']]
            for job in jobs: results.append(job.result())
    finally:
        unchanged=all(sha(ROOT/n)==v for n,v in manifest.items())
        save(output/'execution-summary.json',dict(cases=results,sources_unchanged=unchanged,
             status='executed' if len(results)==3 and unchanged else 'incomplete'))

if __name__ == '__main__': main()
