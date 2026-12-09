#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Deliberately corrupt real replay evidence and verify independent rejection.

Run after a successful replay: python -B experiments/repair_routed/test_audit.py
  --evidence build/.../attempt-02 --output build/.../audit-controls.json
The output is a test receipt, never a replacement simulator result.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiments.repair_routed.audit import audit
from experiments.recipe_preflight.audit import ROW_FIELDS

EVIDENCE=None


def save(path,data):
    Path(path).write_text(json.dumps(data,indent=2)+'\n')


class EvidenceControls(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='repair-routed-audit-')
        self.addCleanup(self.temp.cleanup)
        self.copy=Path(self.temp.name)/'evidence'
        shutil.copytree(EVIDENCE,self.copy,ignore=shutil.ignore_patterns('simulation.vvp','__pycache__'))

    def test_genuine_receipt_reconstructs_exactly(self):
        self.assertEqual(audit(self.copy),json.loads((self.copy/'report.json').read_text()))

    def test_changed_netlist_is_rejected(self):
        with (self.copy/'physical/netlist.v').open('a') as stream:stream.write('\n// substituted bytes\n')
        with self.assertRaisesRegex(ValueError,'Physical input differs'):audit(self.copy)

    def test_behavioral_rtl_cannot_replace_routed_compile(self):
        path=self.copy/'repaired-routed/commands.json'
        commands=json.loads(path.read_text())
        commands[0][-4:]=['/output/attempt-02/source/src/project.v','/output/attempt-02/source/src/programmable_output.v']
        save(path,commands)
        with self.assertRaisesRegex(ValueError,'Compiled sources differ'):audit(self.copy)

    def test_missing_raw_case_is_rejected(self):
        next((self.copy/'repaired-routed/raw').glob('*.csv')).unlink()
        with self.assertRaisesRegex(ValueError,'Raw case inventory differs'):audit(self.copy)

    def test_removed_event_is_detected_independently(self):
        path=self.copy/'repaired-routed/raw/robust-none-target1-h5000000-p0.csv'
        rows=[]
        for values in csv.reader(path.open()):
            row=dict(zip(ROW_FIELDS,map(int,values)))
            row['event']=0
            row['output_value'] &= ~4
            row['uio_out'] &= ~64
            row['uio_in'] &= ~64
            rows.append([row[k] for k in ROW_FIELDS])
        with path.open('w') as stream:csv.writer(stream,lineterminator='\n').writerows(rows)
        # Skip only presentation identity so the semantic failure is inspectable.
        report=audit(self.copy,require_viewer=False)
        case=next(c for c in report['cases']['repaired-routed'] if c['id']=='robust-none-target1-h5000000-p0')
        self.assertEqual(report['status'],'failed')
        self.assertIn('wrong_event_count',case['requirement_failures'])
        self.assertIn('wrong_final_event_level',case['requirement_failures'])

    def test_changed_loaded_hex_is_rejected(self):
        path=self.copy/'repaired-routed/programs/user-0.hex'
        path.write_text('\n'.join(path.read_text().splitlines()[:-1])+'\n')
        with self.assertRaisesRegex(ValueError,'HEX differs'):audit(self.copy)

    def test_viewer_overclaim_is_rejected(self):
        path=self.copy/'index.html'
        path.write_text(path.read_text().replace('120/120','999/999'))
        with self.assertRaisesRegex(ValueError,'Evidence viewer differs'):audit(self.copy)

    def test_missing_license_binding_is_rejected(self):
        path=self.copy/'physical/manifest.json'
        manifest=json.loads(path.read_text());del manifest['LICENSE-IHP'];save(path,manifest)
        with self.assertRaisesRegex(ValueError,'Physical provenance inventory differs'):audit(self.copy)

    def test_saved_summary_lie_is_rejected_by_cli(self):
        path=self.copy/'report.json'
        report=json.loads(path.read_text());report['repaired_routed_passed']=999;save(path,report)
        result=subprocess.run([sys.executable,'-B',str(ROOT/'experiments/repair_routed/audit.py'),str(self.copy),
            '--output',str(Path(self.temp.name)/'audit.json')],capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Saved report differs from independent reconstruction',result.stderr)


class Results(unittest.TextTestResult):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.passed=[]
    def addSuccess(self,test):
        super().addSuccess(test);self.passed.append(test.id())


def main():
    global EVIDENCE
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args();EVIDENCE=args.evidence.resolve()
    if args.output.exists():raise ValueError('Refusing to overwrite test receipt')
    runner=unittest.TextTestRunner(verbosity=2,resultclass=Results)
    result=runner.run(unittest.defaultTestLoader.loadTestsFromTestCase(EvidenceControls))
    save(args.output,dict(schema='repair-routed-audit-controls-v1',status='passed' if result.wasSuccessful() else 'failed',
        tests=result.testsRun,passed=result.passed,failures=[(str(t),text) for t,text in result.failures],
        errors=[(str(t),text) for t,text in result.errors],
        report_sha256=hashlib.sha256((EVIDENCE/'report.json').read_bytes()).hexdigest(),
        auditor_sha256=hashlib.sha256((ROOT/'experiments/repair_routed/audit.py').read_bytes()).hexdigest(),
        test_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()))
    return 0 if result.wasSuccessful() else 1

if __name__=='__main__':raise SystemExit(main())
