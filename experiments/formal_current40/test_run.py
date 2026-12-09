# SPDX-License-Identifier: Apache-2.0
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from experiments.formal_current40 import run
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'test'))
from historical_rtl_fixture import byteops40_source


class CurrentFormalPreparation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = self.base / 'checkout'
        spec = run.plan()
        # This suite exercises the recorded pre-identity formal preparation.
        # Production RTL may advance; the fixture must retain its exact inputs.
        for name, digest in {**spec['current_rtl_sha256'], **spec['inherited_files_sha256'], **spec['new_files_sha256']}.items():
            dest = self.source / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            source = byteops40_source(name) if name in spec['current_rtl_sha256'] else run.ROOT / name
            original = source.read_bytes()
            self.assertEqual(hashlib.sha256(original).hexdigest(), digest, name)
            dest.write_bytes(original)
        self.tools = {name: Path(sys.executable) for name in ('yosys','iverilog','vvp')}
        self.out = self.base / 'result'

    def prepare(self):
        return run.prepare(self.source, self.out, self.tools)

    def test_only_six_identity_files_change_and_originals_remain(self):
        before = {str(p.relative_to(self.source)):run.sha(p) for p in self.source.rglob('*') if p.is_file()}
        self.prepare()
        self.assertEqual(before,{str(p.relative_to(self.source)):run.sha(p) for p in self.source.rglob('*') if p.is_file()})
        changes = run.read(self.out/'adaptations.json')['changes']
        self.assertEqual(len(changes),6)
        self.assertTrue(all(x['path'].endswith(('plan.json','plan.sha256','plan-freeze.json')) for x in changes))
        self.assertEqual(run.read(self.out/'source/experiments/formal_watchdog/plan.json')['core_sha256'],run.plan()['current_rtl_sha256']['src/flex_core.v'])
        run.check_prepared(self.out)

    def test_changed_core_or_property_rejected_before_creation(self):
        for name in ['src/flex_core.v','experiments/formal_watchdog/properties.v']:
            with self.subTest(name=name):
                path=self.source/name;original=path.read_bytes();path.write_bytes(original+b'\n')
                with self.assertRaisesRegex(ValueError,'source binding mismatch'):
                    self.prepare()
                self.assertFalse(self.out.exists())
                path.write_bytes(original)

    def test_scope_and_timeout_cannot_be_relaxed(self):
        self.prepare()
        path=self.out/'source/experiments/formal_watchdog/plan.json'
        value=run.read(path);value['per_process_timeout_seconds']=9999;run.save(path,value)
        with self.assertRaisesRegex(ValueError,'non-identity plan change'):
            run.check_prepared(self.out)

    def test_copied_assertion_cannot_change(self):
        self.prepare()
        path=self.out/'source/experiments/formal_followup/core_closure.vh'
        path.write_text(path.read_text().replace('assert','assume'))
        with self.assertRaisesRegex(ValueError,'outside exact identity'):
            run.check_prepared(self.out)

    def test_prior_attempt_is_preserved(self):
        self.prepare();before=run.sha(self.out/'prepared.json')
        with self.assertRaisesRegex(ValueError,'output must be new'):
            self.prepare()
        self.assertEqual(before,run.sha(self.out/'prepared.json'))

    def test_python_optimization_rejected(self):
        result=subprocess.run([sys.executable,'-O','-B',str(Path(run.__file__)),'--help'],capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('optimization disables inherited assertions',result.stderr)


if __name__=='__main__':
    unittest.main()
