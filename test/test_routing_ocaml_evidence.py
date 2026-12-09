# SPDX-License-Identifier: Apache-2.0
"""Portable OCaml evidence can be audited without its original build directory."""
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from tools import check_routing_ocaml as checker


class RoutingOcamlEvidence(unittest.TestCase):
    def test_real_retained_archive_reaudits_every_raw_history(self):
        result = checker.verify()
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(result['raw_histories_reaudited'], 480)
        self.assertFalse(result['historical_execution_is_current'])
        self.assertEqual({row['path'] for row in result['source_versions']},
                         {'src/flex_core.v', 'src/flex_loader.v', 'src/flex_top.v', 'tools/protocol_program.py', 'tools/hardware_profile.py', 'tools/qualify_trigger.py'})
        self.assertEqual([row['engine'] for row in result['engines']], [0,1])
        for row in result['engines']:
            self.assertEqual(row['pin_mapping'], checker.ROUTES[row['engine']])
            self.assertEqual([case['passed_cases'] for case in row['candidates']], [120,96])
            self.assertEqual([case['status'] for case in row['candidates']], ['qualified','rejected'])

    def test_changed_retained_core_cannot_inherit_success(self):
        import shutil
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shutil.copytree(checker.ROOT/checker.BASE, root/checker.BASE)
            summary = checker.read(checker.ROOT/checker.BASE/'receipt.json')
            for name in summary['source_sha256']:
                dst = root/name; dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(checker.ROOT/name, dst)
            retained = 'experiments/flexibility/rtl/flex_core.v'
            dst = root/retained; dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text('changed frozen comparator')
            with self.assertRaisesRegex(ValueError, '[Rr]etained.*[Cc]ore|Retained OCaml file changed'):
                checker.verify(root)

    def test_changed_current_client_source_cannot_inherit_retained_success(self):
        real = checker.sha
        def different(path):
            return '0'*64 if str(path).endswith('/demo/ocaml-trigger/trigger.ml') else real(path)
        with patch.object(checker, 'sha', side_effect=different), self.assertRaisesRegex(ValueError, 'Retained OCaml file changed'):
            checker.verify()

    def test_unapproved_current_helper_cannot_inherit_retained_success(self):
        real = checker.sha
        def different(path):
            return '0'*64 if str(path).endswith('/tools/hardware_profile.py') else real(path)
        with patch.object(checker, 'sha', side_effect=different), self.assertRaisesRegex(ValueError, 'source differs'):
            checker.verify()

    def test_changed_archived_helper_rejected_before_running_observer(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            checker.extract(checker.ROOT/checker.BASE/'engine0.tar.gz', output)
            source = output/'repaired/source-root/tools/hardware_profile.py'
            source.write_bytes(source.read_bytes() + b'\n# changed after execution\n')
            expected = checker.read(checker.ROOT/checker.BASE/'receipt.json')['source_sha256']
            with self.assertRaisesRegex(ValueError, 'Retained OCaml file changed'):
                checker.check_sources(output/'repaired', checker.ROOT, expected)

    def test_self_consistent_command_edit_still_fails_semantic_contract(self):
        for defect in ('engine','mapping','mask','exit','missing-control'):
            with self.subTest(defect=defect), tempfile.TemporaryDirectory() as folder:
                output = Path(folder)
                checker.extract(checker.ROOT/checker.BASE/'engine0.tar.gz', output)
                receipt = json.loads((output/'receipt.json').read_text())
                commands = json.loads((output/'commands.json').read_text())
                if defect == 'engine': commands[3]['argv'][8] = '1'
                elif defect == 'mapping': commands[3]['argv'][10] = '0,1,2,3'
                elif defect == 'mask': commands[3]['argv'][12] = '15'
                elif defect == 'exit': commands[4]['exit_code'] = 0
                elif defect == 'missing-control': commands.pop()
                path = output/'commands.json';path.write_text(json.dumps(commands))
                receipt['commands_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
                with self.assertRaises(ValueError):
                    checker.check_commands(output,receipt,0)

    def test_archive_links_and_traversal_never_create_output(self):
        for name, kind in (('../escape',tarfile.REGTYPE), ('linked',tarfile.SYMTYPE)):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as folder:
                root=Path(folder);archive=root/'unsafe.tar.gz';output=root/'out';output.mkdir()
                with tarfile.open(archive,'w:gz') as tar:
                    member=tarfile.TarInfo(name);member.type=kind
                    if kind == tarfile.REGTYPE:
                        member.size=1;tar.addfile(member,io.BytesIO(b'x'))
                    else:
                        member.linkname='../escape';tar.addfile(member)
                with self.assertRaisesRegex(ValueError,'Unsafe OCaml archive member'):
                    checker.extract(archive,output)
                self.assertEqual(list(output.iterdir()),[])
                self.assertFalse((root/'escape').exists())


if __name__ == '__main__':
    unittest.main()
