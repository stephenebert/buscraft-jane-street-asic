# SPDX-License-Identifier: Apache-2.0
"""Archive preparation must work without Git and reject mismatched sources."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import run_buscraft40_recovery as recovery
from tools.package_buscraft40 import CORE, LINUX_IMAGE, sha
from historical_recovery_fixture import derive_historical_recovery
from experiments.application_recovery_paths.run import FIXTURE_SOURCES


class SourceIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.source = self.base/'source';self.source.mkdir()
        self.evidence = self.base/'evidence';self.evidence.mkdir()
        (self.source/'module.py').write_text('value = 42\n')
        self.expected = {'module.py':sha(self.source/'module.py')}
        self.packet = dict(core_sha256=CORE, source_commit='a'*40,files={
            'source/module.py':dict(type='file',sha256=self.expected['module.py'],bytes=11)})
        self.save_packet()

    def save_packet(self):
        (self.evidence/'packet-manifest.json').write_text(json.dumps(self.packet)+'\n')

    def test_archive_uses_manifest_and_never_discovers_parent_git(self):
        # Even if an ancestor has a repository, archive provenance must come
        # from its matching packet rather than a convenient parent checkout.
        (self.base/'.git').mkdir()
        with patch.object(recovery.subprocess,'check_output',side_effect=AssertionError('unexpected Git lookup')):
            identity=recovery.source_identity(self.source,self.evidence,self.expected)
        self.assertEqual(identity['kind'],'verified-packet-source')
        self.assertEqual(identity['commit'],'a'*40)
        self.assertEqual(identity['files_sha256'],self.expected)

    def test_changed_missing_or_crossed_archive_manifest_rejected(self):
        original=copy.deepcopy(self.packet)
        for change in [lambda p:p['files'].clear(),
                       lambda p:p['files']['source/module.py'].update(sha256='f'*64),
                       lambda p:p.update(source_commit='not-a-commit'),
                       lambda p:p.update(core_sha256='f'*64)]:
            self.packet=copy.deepcopy(original);change(self.packet);self.save_packet()
            with self.assertRaises(ValueError):
                recovery.source_identity(self.source,self.evidence,self.expected)
        self.packet=original;self.save_packet()
        (self.source/'module.py').write_text('value = 99\n')
        with self.assertRaisesRegex(ValueError,'execution source differs'):
            recovery.source_identity(self.source,self.evidence,self.expected)

    def test_explicit_git_checkout_must_be_its_own_root(self):
        (self.source/'.git').mkdir()
        with patch.object(recovery.subprocess,'check_output',side_effect=[str(self.source)+'\n','b'*40+'\n','']):
            identity=recovery.source_identity(self.source,self.evidence,self.expected)
        self.assertEqual(identity['kind'],'git-checkout')
        self.assertEqual(identity['commit'],'b'*40)
        with patch.object(recovery.subprocess,'check_output',return_value=str(self.base)+'\n'):
            with self.assertRaisesRegex(ValueError,'Git root'):
                recovery.source_identity(self.source,self.evidence,self.expected)

    def test_real_prepare_outside_git_and_with_no_git_on_path(self):
        source=self.base/'derived'
        derivation=derive_historical_recovery(source,40_000_000)
        original=(source/'experiments/application_recovery_paths/run.py').read_bytes()
        identity=dict(kind='verified-packet-source',commit='c'*40,packet_manifest_sha256='d'*64,
                      files_sha256=derivation['original_sources'])
        note=recovery.bind_prepare_identity(source,derivation,identity)
        self.assertNotEqual(original,(source/'experiments/application_recovery_paths/run.py').read_bytes())
        self.assertEqual(sha(source/'experiments/application_recovery_paths/run.py'),
                         derivation['derived_sources']['experiments/application_recovery_paths/run.py'])
        artifacts=self.base/'artifacts';(artifacts/'kernel-artifacts').mkdir(parents=True)
        (artifacts/'kernel-artifacts/Image').write_bytes(b'fixture-only kernel identity')
        (artifacts/'kernel-artifacts/config').write_bytes(b'fixture-only config identity')
        fixture=self.base/'fixture';fixture.mkdir()
        (fixture/'kernel_fixture.ko').write_bytes(b'fixture-only module identity')
        (fixture/'fixture-build.log').write_text('Synthetic preparation-only input; no execution claim.\n')
        receipt=dict(exit_code=0,fixture_sha256=sha(fixture/'kernel_fixture.ko'),
            kernel_image_sha256=sha(artifacts/'kernel-artifacts/Image'),
            kernel_config_sha256=sha(artifacts/'kernel-artifacts/config'),
            sources={n:sha(source/n) for n in FIXTURE_SOURCES})
        (fixture/'fixture-build.json').write_text(json.dumps(receipt)+'\n')
        output=self.base/'prepared'
        env={k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
        env.update(PATH='',PYTHONDONTWRITEBYTECODE='1')
        command=[sys.executable,'-I','-B',str(source/'experiments/application_recovery_paths/run.py'),
                 'prepare','--output',str(output),'--artifacts',str(artifacts),
                 '--fixture',str(fixture/'kernel_fixture.ko'),'--phase','measured','--runtime-image',LINUX_IMAGE]
        result=subprocess.run(command,cwd=self.base,env=env,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        freeze=json.loads((output/'freeze.json').read_text())
        self.assertEqual(freeze['source_parent_commit'],'c'*40)
        self.assertEqual(freeze['source_identity_note'],note)
        self.assertEqual(freeze['source_manifest']['experiments/application_recovery_paths/run.py'],
                         derivation['derived_sources']['experiments/application_recovery_paths/run.py'])
        self.assertNotIn('subprocess.check_output([\'git\'',
                         (output/'source/experiments/application_recovery_paths/run.py').read_text())


if __name__=='__main__':
    unittest.main()
