# SPDX-License-Identifier: Apache-2.0
"""Archive safety controls. The real packet also receives a full offline restore."""
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from tools import package_identity_supplement as p


class PacketSafety(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.data = self.root / 'source'; self.data.write_bytes(b'original report\n')
        self.value = p.sha(self.data)
        self.manifest = dict(schema=p.SCHEMA, candidate_rtl_sha256={},
            original_path_map={p.ORIGINAL + '/': 'candidate/'},
            files={'candidate/trace.csv': dict(type='file', sha256=self.value,
                bytes=self.data.stat().st_size, mode=0o644)})
        self.external = self.root / 'published.json'; self.external.write_bytes(p.encode(self.manifest))
        for name, value in (('RTL', {}), ('ANCHORS', {})):
            mock = patch.object(p, name, value); mock.start(); self.addCleanup(mock.stop)
        # Archive tests isolate the container boundary. Real packet semantics
        # are separately checked by build and the bounded restore experiment.
        mock = patch.object(p, 'check_results', side_effect=lambda *args: {'status': 'passed'})
        mock.start(); self.addCleanup(mock.stop)

    def packet(self, name='packet.tar.gz'):
        out = self.root / name
        p.write_bundle(out, self.manifest, {self.value: self.data})
        return out

    def custom(self, entries):
        out = self.root / 'custom.tar.gz'
        with tarfile.open(out, 'w:gz') as tar:
            for name, body, kind in entries:
                member = tarfile.TarInfo(name); member.type = kind; member.size = len(body)
                tar.addfile(member, io.BytesIO(body))
        return out

    def test_deterministic_archive_and_independent_restore(self):
        one, two = self.packet(), self.packet('second.tar.gz')
        self.assertEqual(one.read_bytes(), two.read_bytes())
        out = self.root / 'elsewhere'
        p.restore(one, out, self.external)
        self.assertEqual((out / 'candidate/trace.csv').read_bytes(), self.data.read_bytes())
        p.verify_restored(out, self.external)

    def test_existing_output_is_never_overwritten(self):
        with self.assertRaisesRegex(ValueError, 'preserve existing'):
            p.restore(self.packet(), self.root, self.external)

    def test_symlink_parent_rejected(self):
        link = self.root / 'link'; link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            p.new_directory(link / 'out')

    def test_restored_byte_tamper(self):
        out = self.root / 'out'; p.restore(self.packet(), out, self.external)
        (out / 'candidate/trace.csv').write_bytes(b'changed  report\n')
        with self.assertRaisesRegex(ValueError, 'restored bytes differ'):
            p.verify_restored(out, self.external)

    def test_self_consistent_manifest_edit_rejected(self):
        out = self.root / 'out'; p.restore(self.packet(), out, self.external)
        changed = out / 'candidate/trace.csv'; changed.write_bytes(b'forged report\n')
        manifest = json.loads((out / p.MANIFEST).read_text())
        entry = manifest['files']['candidate/trace.csv']
        entry['sha256'] = p.sha(changed); entry['bytes'] = changed.stat().st_size
        (out / p.MANIFEST).write_bytes(p.encode(manifest))
        with self.assertRaisesRegex(ValueError, 'published manifest differs'):
            p.verify_restored(out, self.external)

    def test_unsafe_name_and_collision(self):
        for name in ('/absolute', '../parent', 'a/../b', 'a//b', 'a\\b'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                p.safe_name(name)
        self.manifest['files']['candidate/trace.csv/child'] = self.manifest['files']['candidate/trace.csv']
        with self.assertRaisesRegex(ValueError, 'collision'):
            p.validate_manifest(self.manifest)

    def test_duplicate_missing_unexpected_and_nonregular_members(self):
        header = ('manifest.json', p.encode(self.manifest), tarfile.REGTYPE)
        blob = ('blobs/' + self.value, self.data.read_bytes(), tarfile.REGTYPE)
        for index, entries in enumerate(([header, blob, blob], [header],
                [header, blob, ('unexpected', b'x', tarfile.REGTYPE)],
                [header, ('blobs/' + self.value, b'', tarfile.SYMTYPE)])):
            with self.subTest(index=index), self.assertRaises(ValueError):
                p.scan_bundle(self.custom(entries), expected_manifest=self.external)

    def test_corrupt_blob_rejected(self):
        entries = [('manifest.json', p.encode(self.manifest), tarfile.REGTYPE),
                   ('blobs/' + self.value, b'Original report\n', tarfile.REGTYPE)]
        with self.assertRaisesRegex(ValueError, 'blob digest differs'):
            p.scan_bundle(self.custom(entries), expected_manifest=self.external)

    def test_qualified_anchor_cannot_be_redefined(self):
        with patch.object(p, 'ANCHORS', {'trace.csv': '0' * 64}):
            with self.assertRaisesRegex(ValueError, 'anchor changed'):
                p.validate_manifest(self.manifest)

    def test_archive_path_replacement_during_validation_rejected(self):
        bundle = self.packet()
        def replace(*args):
            replacement = self.root / 'replacement'
            replacement.write_bytes(bundle.read_bytes() + b'changed')
            replacement.replace(bundle)
            return {'status': 'passed'}
        with patch.object(p, 'check_results', side_effect=replace):
            with self.assertRaisesRegex(ValueError, 'archive changed during verification'):
                p.scan_bundle(bundle, expected_manifest=self.external)


if __name__ == '__main__':
    unittest.main()
