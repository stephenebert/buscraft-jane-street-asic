# SPDX-License-Identifier: Apache-2.0
"""Small acceptance and archival controls; no physical run is packaged here."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from experiments.hardware_physical import package as pack


def saved(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))
    return path


def setup_fixture(name='setup-margin-2ns', value=0.5):
    measured = {'timing__setup__ws__corner:'+c:value for c in pack.CORNERS}
    corners = {c:value for c in pack.CORNERS}
    audit = {'sections':{'physical_metrics':{'details':{'corners':{
        c:{'timing__setup__ws':value} for c in pack.CORNERS}}}}}
    if name == 'default': return audit, {}, measured, None
    settings = {'PL_RESIZER_SETUP_SLACK_MARGIN':2.0,'GRT_RESIZER_SETUP_SLACK_MARGIN':2.0}
    audit.update(optimization_profile=name, optimizer_setting_changes=settings, minimum_setup_target_ns=0.5,
        setup_margin_check=dict(profile=name, required_minimum_ns=0.5, minimum_setup_ns=value,
                               setup_by_corner_ns=corners, status='passed'))
    return audit, {'optimization_profile':name}, measured, {'profile':name}


class SetupAcceptanceTests(unittest.TestCase):
    def test_historical_default_and_exact_half_ns_boundary(self):
        self.assertEqual(pack.setup_profile(*setup_fixture('default',0.039))['required_minimum_ns'], 0)
        self.assertEqual(pack.setup_profile(*setup_fixture())['required_minimum_ns'], 0.5)

    def test_every_corner_must_meet_unchanged_target(self):
        for corner in pack.CORNERS:
            for bad in (0.499999, -0.01, float('nan'), float('inf'), True, None):
                args = setup_fixture(); args[2]['timing__setup__ws__corner:'+corner] = bad
                with self.subTest(corner=corner, value=bad):
                    with self.assertRaises(ValueError): pack.setup_profile(*args)

    def test_relabeled_or_relaxed_receipts_refused(self):
        mutations = [lambda a:a[0].update(minimum_setup_target_ns=0.25),
            lambda a:a[0]['setup_margin_check'].update(required_minimum_ns=0.25),
            lambda a:a[0].update(optimization_profile='default'),
            lambda a:a[0]['optimizer_setting_changes'].update(PL_RESIZER_SETUP_SLACK_MARGIN=1.0),
            lambda a:a[0]['setup_margin_check'].update(minimum_setup_ns=0.6),
            lambda a:a[3].update(profile='setup-margin-1ns')]
        for mutate in mutations:
            args = setup_fixture(); mutate(args)
            with self.assertRaises(ValueError): pack.setup_profile(*args)

    def test_all_nine_official_checks_remain_mandatory_without_skips(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'results.xml'
            def xml(names, skip=False):
                suite=ET.Element('testsuite', failures='0', errors='0', skipped='0')
                for name in names: ET.SubElement(suite,'testcase',name=name)
                if skip: ET.SubElement(suite[0],'skipped')
                ET.ElementTree(suite).write(path)
            xml(pack.CHECKS)
            self.assertEqual(len(pack.verify_xml(path)),9)
            for names,skip in [(pack.CHECKS[:-1],False),
                               (pack.CHECKS+[pack.CHECKS[0]],False), (pack.CHECKS,True)]:
                xml(names,skip)
                with self.assertRaises(ValueError): pack.verify_xml(path)


class SnapshotRetentionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.original = self.root/'auditor.py'; self.original.write_text('old checked source\n')
        self.old_sha = pack.sha(self.original)
        self.snapshot = self.root/'sources/auditor.py'; self.snapshot.parent.mkdir()
        self.snapshot.write_bytes(self.original.read_bytes())
        self.manifest = saved(self.root/'source-snapshots.json', {
            'schema':'buscraft-audit-source-snapshots-v1', 'sources':{str(self.original):{
                'snapshot':'sources/auditor.py', 'sha256':self.old_sha, 'bytes':self.snapshot.stat().st_size}}})

    def test_changed_original_uses_bound_historical_bytes_and_names_them(self):
        self.original.write_text('new current source\n')
        files = pack.Files([self.manifest])
        retained = files.bound(self.original, self.old_sha)
        self.assertEqual(retained, self.snapshot)
        self.assertEqual(files.bindings[0], dict(original=str(self.original),retained=str(self.snapshot),
                                               sha256=self.old_sha,historical_snapshot=True))
        self.assertNotIn(str(self.original), [item['source'] for item in files.items.values()])

    def test_current_matching_source_remains_supported(self):
        files = pack.Files()
        self.assertEqual(files.bound(self.original,self.old_sha), self.original)
        self.assertFalse(files.bindings[0]['historical_snapshot'])

    def test_missing_or_corrupted_historical_bytes_cannot_be_packaged(self):
        self.original.write_text('new source')
        with self.assertRaises(ValueError): pack.Files().bound(self.original,self.old_sha)
        self.snapshot.write_text('damaged source')
        with self.assertRaises(ValueError): pack.Files([self.manifest])

    def test_snapshot_path_cannot_escape_manifest(self):
        value = json.loads(self.manifest.read_text())
        value['sources'][str(self.original)]['snapshot'] = '../outside.py'
        saved(self.manifest,value)
        with self.assertRaises(ValueError): pack.Files([self.manifest])


class RejectedTrialTests(unittest.TestCase):
    def fixture(self, root):
        physical, audit_root = root/'physical', root/'audit'
        audit_root.mkdir()
        measured = saved(physical/'runs/candidate/final/metrics.json',
                        {'timing__setup__ws__corner:'+c:0.2 for c in pack.CORNERS})
        prep = saved(physical/'preparation.json', {'optimization_profile':'setup-margin-1ns'})
        opt = saved(physical/'input/optimization.json', {'profile':'setup-margin-1ns'})
        source = root/'experiments/hardware_physical/audit.py'; source.parent.mkdir(parents=True)
        source.write_text('old auditor bytes')
        snapshot = audit_root/'source-snapshots/audit.py'; snapshot.parent.mkdir()
        snapshot.write_bytes(source.read_bytes())
        manifest = saved(audit_root/'source-snapshots.json', {
            'schema':'buscraft-audit-source-snapshots-v1','sources':{str(source):{
                'snapshot':'source-snapshots/audit.py','sha256':pack.sha(source),'bytes':source.stat().st_size}}})
        error = 'setup-margin-1ns minimum setup slack 0.200000000 ns is below 0.500 ns target'
        sections = {name:{'status':'passed'} for name in ('source_and_runtime','export_identity',
            'timing_coverage','physical_check_scope','stage_warning_inventory')}
        sections['physical_metrics'] = {'status':'failed','error':error}
        report = dict(schema='buscraft-hardware-physical-audit-v1',status='failed',baseline_commit=pack.BASELINE,
            candidate_core_sha256=pack.CORE,clock_mhz=40,baseline_replaced=False,
            optimization_profile='setup-margin-1ns',minimum_setup_target_ns=0.5,
            optimizer_setting_changes={'PL_RESIZER_SETUP_SLACK_MARGIN':1.0,'GRT_RESIZER_SETUP_SLACK_MARGIN':1.0},
            physical_metric_checks=28,physical_metric_errors=[],sections=sections,
            errors=['physical_metrics: '+error],audit_source_sha256=pack.sha(source),
            evidence={str(p):{'sha256':pack.sha(p),'bytes':p.stat().st_size} for p in (measured,prep,opt,source)})
        saved(audit_root/'audit.json',report)
        source.write_text('current auditor changed')
        return audit_root,manifest,report

    def test_failed_trial_preserves_every_bound_byte_without_current_source_claim(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); audit_root,manifest,report=self.fixture(root)
            with patch.object(pack,'ROOT',root):
                result=pack.retain_rejected(audit_root,pack.Files([manifest]))
            self.assertEqual(result['minimum_setup_ns'],0.2)
            self.assertEqual(result['unavailable_bound_files'],[])
            self.assertEqual(len(result['bound_files']),len(report['evidence']))
            self.assertEqual(Path(result['audit_source_retained']).parent.name,'source-snapshots')

    def test_other_failures_or_missing_snapshot_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); audit_root,manifest,report=self.fixture(root)
            with patch.object(pack,'ROOT',root):
                with self.assertRaises(ValueError): pack.retain_rejected(audit_root,pack.Files())
                for key,value in [('status','passed'),('minimum_setup_target_ns',0.25),
                                  ('physical_metric_checks',27),('physical_metric_errors',['DRC failed'])]:
                    changed=copy.deepcopy(report); changed[key]=value; saved(audit_root/'audit.json',changed)
                    with self.assertRaises(ValueError): pack.retain_rejected(audit_root,pack.Files([manifest]))


if __name__ == '__main__': unittest.main()
