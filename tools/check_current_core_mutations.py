#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the finite current-core review catalog in isolated local Icarus copies.

No CAD, hardware, downloads or edits to production RTL. Use an existing Python
venv with cocotb and a local Icarus installation. The report requires a passing
13-case baseline and each of the nine named defects to fail its paired check;
compile/import errors and incomplete suites never count as killed mutants.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ('src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v')
CATALOG = ROOT / 'test/current_core_mutations.json'


def hashes():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in SOURCES}


def summarize_case(case, name, mutation, returncode, log, execution_error=None):
    """Keep partial observations without treating a broken run as a result."""
    xml = case / 'results.xml'
    issues = [execution_error] if execution_error else []
    tests = []
    if xml.exists():
        try:
            tests = ET.parse(xml).findall('.//testcase')
        except ET.ParseError as error:
            issues.append('invalid results.xml: ' + str(error))
    else:
        issues.append('missing results.xml; inspect run.log and the cocotb environment')
    failures = [test.get('name') for test in tests if test.find('failure') is not None]
    errors = [test.get('name') for test in tests
              if test.find('error') is not None or test.find('skipped') is not None
              or (test.find('failure') is not None
                  and test.find('failure').get('error_type') != 'AssertionError')]
    names = [test.get('name') for test in tests]
    if len(names) != len(set(names)) or None in names:
        issues.append('missing or duplicate test name')
    if returncode is not None and (returncode < 0 or returncode in (134, 137, 139)):
        issues.append('process terminated abnormally')
    if re.search(r'segmentation fault|core dumped|bus error', log, re.IGNORECASE):
        issues.append('process crash reported in run.log')
    expected = 9 if mutation else 13
    complete = len(tests) == expected and not errors and not issues
    if mutation:
        passed = complete and returncode == 2 and mutation['test'] in failures
    else:
        passed = complete and returncode == 0 and not failures
    result = dict(case=name, test_count=len(tests), expected_count=expected,
                  failures=failures, errors_or_skips=errors,
                  infrastructure_errors=issues, returncode=returncode, passed=passed,
                  log_path=str(case / 'run.log'), results_xml=str(xml))
    (case / 'case-result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result), flush=True)
    return result


def run_case(output, name, mutation, iverilog):
    case = output / name
    case.mkdir()
    for source in SOURCES:
        text = (ROOT / source).read_text()
        if mutation and source == mutation['source']:
            if text.count(mutation['old']) != mutation['occurrences']:
                raise ValueError(f"{name}: mutation match count changed; review the current source")
            text = text.replace(mutation['old'], mutation['new'])
        (case / Path(source).name).write_text(text)
    # No VCD: only public ports are in this fixture and cocotb is the clock owner.
    fixture = (ROOT / 'test/flex_submission_tb.v').read_text()
    begin = fixture.index('  initial begin')
    end = fixture.index('  end', begin) + len('  end')
    (case / 'tb.v').write_text(fixture[:begin] + fixture[end:])
    modules = 'test_current_core_review' + ('' if mutation else ',test_firmware_boundaries')
    (case / 'Makefile').write_text('''SIM = icarus
TOPLEVEL_LANG = verilog
TOPLEVEL = tb
COMPILE_ARGS += -g2012
VERILOG_SOURCES = $(CURDIR)/flex_core.v $(CURDIR)/flex_loader.v $(CURDIR)/flex_top.v $(CURDIR)/tb.v
include $(shell cocotb-config --makefiles)/Makefile.sim
''')
    env = dict(os.environ)
    env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + str(iverilog.parent) + os.pathsep + env.get('PATH', '')
    env['PYTHONPATH'] = os.pathsep.join([str(ROOT), str(ROOT / 'test')])
    env['BUSCRAFT_CLOCK_PERIOD_PS'] = '25000'
    # Bind make/cocotb to this existing interpreter; no package installation.
    env['PYTHON_BIN'] = sys.executable
    # OSS CAD Suite's vvp shell wrapper overwrites PYTHONHOME. Its libexec
    # binary preserves the chosen existing venv; ordinary installs use bin.
    runtime_dir = iverilog.parent.parent / 'libexec'
    if not (runtime_dir / 'vvp').is_file():
        runtime_dir = iverilog.parent
    command = ['make', '-s', '-C', str(case), f'COCOTB_TEST_MODULES={modules}',
               f'COCOTB_RESULTS_FILE={case / "results.xml"}', f'CMD={iverilog}',
               f'ICARUS_BIN_DIR={runtime_dir}']
    error = None
    returncode = None
    try:
        completed = subprocess.run(command, env=env, capture_output=True, text=True, timeout=180)
        log = completed.stdout + completed.stderr
        returncode = completed.returncode
    except subprocess.TimeoutExpired as failure:
        def text(value):
            return value.decode(errors='replace') if isinstance(value, bytes) else value or ''
        log = text(failure.stdout) + text(failure.stderr)
        error = 'simulator command exceeded 180 seconds'
    except OSError as failure:
        log = str(failure) + '\n'
        error = 'could not launch simulator command: ' + str(failure)
    (case / 'run.log').write_text(log)
    # Preserve XML and raw output even when the process crashes after producing
    # observations. A crash, timeout or incomplete suite remains a failed run.
    return summarize_case(case, name, mutation, returncode, log, error)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='new receipt directory')
    parser.add_argument('--iverilog', type=Path, default=Path(shutil.which('iverilog') or 'iverilog'))
    args = parser.parse_args(argv)
    output = args.output.resolve()
    original = hashes()
    inputs = (*SOURCES, 'tools/check_current_core_mutations.py', 'tools/protocol_program.py',
              'tools/reply_sequence.py', 'tools/hardware_profile.py',
              'test/current_core_mutations.json', 'test/test_current_core_review.py',
              'test/test_firmware_boundaries.py', 'test/flex_submission_tb.v',
              'test/test_flex_submission.py', 'test/test_routing_submission.py',
              'test/test_identity_submission.py', 'test/build_clock.py')
    input_hashes = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in inputs}
    try:
        output.mkdir(parents=True, exist_ok=False)
        catalog = json.loads(CATALOG.read_text())
        cases = [run_case(output, 'baseline', None, args.iverilog.resolve())]
        if cases[0]['passed']:
            for mutation in catalog['mutations']:
                cases.append(run_case(output, mutation['id'], mutation, args.iverilog.resolve()))
        unchanged = hashes() == original
        passed = unchanged and len(cases) == 10 and all(case['passed'] for case in cases)
        report = dict(schema='buscraft-current-core-review-result-v1', passed=passed,
                      source_sha256=original, production_sources_unchanged=unchanged,
                      input_sha256=input_hashes,
                      catalog_sha256=hashlib.sha256(CATALOG.read_bytes()).hexdigest(),
                      python=sys.executable, iverilog=str(args.iverilog.resolve()),
                      scope='Functional simulation only; nine finite defect controls, not exhaustive mutation coverage.',
                      cases=cases)
        (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
        return 0 if passed else 1
    except (OSError, ValueError, subprocess.TimeoutExpired, ET.ParseError) as error:
        parser.exit(2, f'current-core mutation check: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
