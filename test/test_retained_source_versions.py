# SPDX-License-Identifier: Apache-2.0
"""Source separation is explicit; it never turns historical passes into new ones."""
import hashlib
from pathlib import Path
import shutil
import tempfile
import unittest

from tools.retained_source_versions import (
    CURRENT, CURRENT_COMMIT, CURRENT_SOURCE_COMMITS, HISTORICAL, RETAINED, compare,
)

ROOT = Path(__file__).resolve().parents[1]


class RetainedSourceVersionsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in CURRENT:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            # Original-layout fixtures continue to exercise old manifests.
            source = RETAINED[name][0] if name in RETAINED else name
            shutil.copyfile(ROOT / source, target)

    def retain(self, name):
        relative, sha = RETAINED[name]
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
        return target, sha

    def test_relocated_core_reports_live_difference_without_qualifying_it(self):
        retained, sha = self.retain('src/flex_core.v')
        live = self.root / 'src/flex_core.v'
        live.parent.mkdir(parents=True, exist_ok=True)
        live.write_bytes(b'different current circuit')
        result = compare(self.root, 'src/flex_core.v', sha)
        self.assertEqual(result['retained_sha256'], sha)
        self.assertNotEqual(result['current_sha256'], sha)
        self.assertFalse(result['historical_execution_is_current'])
        self.assertFalse(result['current_implementation_qualified'])
        retained.write_bytes(b'changed retained circuit')
        with self.assertRaisesRegex(ValueError, 'retained source differs'):
            compare(self.root, 'src/flex_core.v', sha)

    def test_relocated_helper_cannot_replace_execution_hash(self):
        _, sha = self.retain('tools/protocol_program.py')
        with self.assertRaisesRegex(ValueError, 'retained source differs'):
            compare(self.root, 'tools/protocol_program.py', sha)

    def test_retained_loader_top_and_notice_keep_exact_old_bytes(self):
        for name in ('src/flex_loader.v', 'src/flex_top.v', 'NOTICE'):
            with self.subTest(name=name):
                retained, sha = self.retain(name)
                live = self.root / name
                live.parent.mkdir(parents=True, exist_ok=True)
                live.write_bytes(b'new live revision')
                result = compare(self.root, name, sha)
                self.assertFalse(result['current_implementation_qualified'])
                self.assertEqual(result['retained_sha256'], sha)
                with self.assertRaisesRegex(ValueError, 'retained source differs'):
                    compare(self.root, name, '0' * 64)
                retained.write_bytes(b'changed historical bytes')
                with self.assertRaisesRegex(ValueError, 'retained source differs'):
                    compare(self.root, name, sha)

    def test_relocated_core_cannot_be_a_symlink(self):
        retained, sha = self.retain('src/flex_core.v')
        retained.unlink()
        retained.symlink_to(ROOT / RETAINED['src/flex_core.v'][0])
        with self.assertRaisesRegex(ValueError, 'linked evidence source'):
            compare(self.root, 'src/flex_core.v', sha)

    def test_each_known_historical_version_reports_both_identities(self):
        for name, versions in HISTORICAL.items():
            for recorded in versions:
                with self.subTest(name=name, recorded=recorded):
                    change = compare(self.root, name, recorded)
                    self.assertEqual(change, dict(path=name, execution_sha256=recorded,
                        current_sha256=CURRENT[name],
                        current_source_commit=CURRENT_SOURCE_COMMITS.get(name, CURRENT_COMMIT),
                        historical_execution_is_current=False))

    def test_arbitrary_historical_hash_rejected(self):
        for name in CURRENT:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'source differs'):
                compare(self.root, name, '0' * 64)

    def test_unexpected_current_helper_rejected_even_if_both_hashes_changed(self):
        for name, versions in HISTORICAL.items():
            with self.subTest(name=name):
                target = self.root / name
                target.write_bytes(target.read_bytes() + b'\n# altered helper\n')
                changed = hashlib.sha256(target.read_bytes()).hexdigest()
                for recorded in (next(iter(versions)), changed):
                    with self.assertRaisesRegex(ValueError, 'source differs'):
                        compare(self.root, name, recorded)

    def test_unchanged_unlisted_source_is_checked_exactly(self):
        name = 'other.py'
        target = self.root / name
        target.write_text('original')
        original = hashlib.sha256(target.read_bytes()).hexdigest()
        self.assertIsNone(compare(self.root, name, original))
        target.write_text('changed')
        with self.assertRaisesRegex(ValueError, 'source differs'):
            compare(self.root, name, original)

    def test_supplied_hash_cannot_override_on_disk_bytes(self):
        name = next(iter(CURRENT))
        with self.assertRaisesRegex(ValueError, 'source differs'):
            compare(self.root, name, next(iter(HISTORICAL[name])), '0' * 64)

    def test_symlinked_helper_rejected(self):
        name = next(iter(CURRENT))
        target = self.root / name
        target.unlink()
        target.symlink_to(ROOT / name)
        with self.assertRaisesRegex(ValueError, 'linked evidence source'):
            compare(self.root, name, next(iter(HISTORICAL[name])))


if __name__ == '__main__':
    unittest.main()
