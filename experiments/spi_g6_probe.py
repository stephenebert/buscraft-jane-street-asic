#!/usr/bin/env python3
"""Recorded model probe for one predeclared SPI capability query.

The WAIT9 repair was supplied by ordinary manual timing analysis. This script
checks supplied images; it does not synthesize or prove absence of programs.
Independent RTL validation is in spi_g6_validate.py.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.spi_capability_gate import run_model, waveform, requirements


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    source = ROOT / 'experiments/spi_g6_programs.json'
    images = json.loads(source.read_text())
    groups = {}
    start = time.monotonic()
    records = args.output / 'observations.jsonl'
    with records.open('w') as stream:
        for name, words in images.items():
            assert 0 < len(words) <= 64
            assert all(type(w) is int and 0 <= w <= 65535 for w in words)
            counts, passed, examples = Counter(), 0, []
            min_setup = min_hold = 10**9
            for command in range(256):
                for phase in (0, 1, 8, 15):
                    for offset in (32, 47):
                        events, end = waveform(command, 6, phase, offset)
                        observed = run_model(words, events, end)
                        verdict = requirements(observed, command)
                        failures = [k for k, v in verdict.items() if not v]
                        counts.update(failures)
                        passed += not failures
                        min_setup = min(min_setup, min(observed['setup']))
                        min_hold = min(min_hold, min(observed['hold']))
                        record = dict(image=name, command=command, phase=phase,
                                      offset=offset, result=observed, failures=failures)
                        stream.write(json.dumps(record, separators=(',', ':')) + '\n')
                        if failures and len(examples) < 8:
                            examples.append(record)
            groups[name] = dict(cases=2048, passed=passed,
                                failures_by_requirement=dict(counts),
                                minimum_setup_units=min_setup,
                                minimum_hold_units=min_hold, examples=examples)
            print(name, passed, '/ 2048', dict(counts), flush=True)
    sources = [source, Path(__file__), ROOT/'experiments/spi_capability_gate.py',
               ROOT/'tools/program_timing.py', ROOT/'src/programmable_output.v',
               ROOT/'src/project.v', ROOT/'docs/spi-g6-capability-plan.md']
    report = dict(schema=1, stage='model_only', gap_clocks=6, unit_ps=3125,
                  elapsed_seconds=time.monotonic()-start, groups=groups,
                  candidate_origin='One manually predicted WAIT9 repair; no synthesis.',
                  source_hashes={str(p.relative_to(ROOT)): digest(p) for p in sources},
                  observations_sha256=digest(records))
    (args.output/'report.json').write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()
