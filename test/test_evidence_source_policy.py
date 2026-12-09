# SPDX-License-Identifier: Apache-2.0
"""Narrow live-document drift must not relax archived bytes or executable checks."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from tools.evidence_source_policy import (
    DOCUMENTATION_SOURCES, POLICY_PATH, POLICY_SOURCES, RETAINED,
    compare_source, digest, file_at, validate_policy,
)

ROOT = Path(__file__).resolve().parents[1]


class EvidenceSourcePolicyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        paths = ({POLICY_PATH, 'experiments/sdf_inventory/audit.py'} | POLICY_SOURCES
                 | set(RETAINED) | DOCUMENTATION_SOURCES
                 | {record['archive'] for record in RETAINED.values()})
        for name in paths:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        self.policy = json.loads((self.root / POLICY_PATH).read_text())

    def write_policy(self):
        (self.root / POLICY_PATH).write_text(json.dumps(self.policy))

    def test_current_policy_and_retained_wrappers_verified(self):
        policy = validate_policy(self.root)
        for name, record in RETAINED.items():
            change = compare_source(self.root, name, record['archived_sha256'], policy)
            self.assertEqual(change['kind'], 'approved_wrapper_update')
            self.assertEqual(change['current_sha256'], digest(self.root / name))

    def test_five_documents_may_evolve_with_recorded_hashes(self):
        policy = validate_policy(self.root)
        for name in sorted(DOCUMENTATION_SOURCES):
            target = self.root / name
            old = digest(target)
            target.write_bytes(target.read_bytes() + b'\nEditorial clarification.\n')
            change = compare_source(self.root, name, old, policy)
            self.assertEqual(change, dict(path=name, archived_sha256=old,
                                         current_sha256=digest(target), kind='documentation'))
        validate_policy(self.root)

    def test_unchanged_source_has_no_drift(self):
        name = 'experiments/sdf_inventory/audit.py'
        self.assertIsNone(compare_source(self.root, name, digest(self.root / name),
                                         validate_policy(self.root)))

    def test_auditor_edit_rejected(self):
        policy = validate_policy(self.root)
        name = 'experiments/sdf_inventory/audit.py'
        old = digest(self.root / name)
        (self.root / name).write_text('# altered checker\n')
        with self.assertRaisesRegex(ValueError, 'current hardware-limit checker/source differs'):
            compare_source(self.root, name, old, policy)

    def test_wrapper_edit_rejected(self):
        for name in RETAINED:
            with self.subTest(wrapper=name):
                target = self.root / name
                original = target.read_bytes()
                target.write_text('# altered restoration wrapper\n')
                with self.assertRaisesRegex(ValueError, 'approved evidence source hash differs'):
                    validate_policy(self.root)
                target.write_bytes(original)

    def test_wrapper_comparison_also_rejects_current_drift(self):
        policy = validate_policy(self.root)
        for name, record in RETAINED.items():
            with self.subTest(wrapper=name):
                target = self.root / name
                original = target.read_bytes()
                target.write_text('# altered after policy validation\n')
                with self.assertRaisesRegex(ValueError, 'approved wrapper hash differs'):
                    compare_source(self.root, name, record['archived_sha256'], policy)
                target.write_bytes(original)

    def test_helper_edit_rejected(self):
        (self.root / 'tools/evidence_source_policy.py').write_text('# altered policy helper\n')
        with self.assertRaisesRegex(ValueError, 'approved evidence source hash differs'):
            validate_policy(self.root)

    def test_executable_cannot_be_reclassified_as_prose(self):
        self.policy['documentation_sources'].append('experiments/sdf_inventory/audit.py')
        self.write_policy()
        with self.assertRaisesRegex(ValueError, 'evidence documentation policy differs'):
            validate_policy(self.root)

    def test_unlisted_source_replacement_rejected(self):
        self.policy['current_sha256']['experiments/sdf_inventory/audit.py'] = digest(
            self.root / 'experiments/sdf_inventory/audit.py')
        self.write_policy()
        with self.assertRaisesRegex(ValueError, 'approved evidence source set differs'):
            validate_policy(self.root)

    def test_retained_hash_substitution_rejected(self):
        self.policy['retained'][next(iter(RETAINED))]['archived_sha256'] = '0' * 64
        self.write_policy()
        with self.assertRaisesRegex(ValueError, 'retained evidence policy differs'):
            validate_policy(self.root)

    def test_current_hash_substitution_rejected(self):
        self.policy['current_sha256'][next(iter(RETAINED))] = '0' * 64
        self.write_policy()
        with self.assertRaisesRegex(ValueError, 'approved evidence source hash differs'):
            validate_policy(self.root)

    def test_archive_edit_rejected(self):
        archive = self.root / next(iter(RETAINED.values()))['archive']
        archive.write_bytes(archive.read_bytes() + b'altered')
        with self.assertRaisesRegex(ValueError, 'retained policy archive differs'):
            validate_policy(self.root)

    def test_compared_wrapper_must_match_retained_hash(self):
        policy = validate_policy(self.root)
        for name in RETAINED:
            with self.subTest(wrapper=name), self.assertRaisesRegex(ValueError, 'retained wrapper hash differs'):
                compare_source(self.root, name, '0' * 64, policy)

    def test_duplicate_policy_key_rejected(self):
        target = self.root / POLICY_PATH
        target.write_text('{"schema":"one","schema":"two"}')
        with self.assertRaisesRegex(ValueError, 'duplicate evidence policy key'):
            validate_policy(self.root)

    def test_noncanonical_paths_rejected(self):
        for name in ('', '.', '../outside', '/outside', 'a//b', 'a/./b', 'a\\b', 'a\x00b'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                file_at(self.root, name)

    def test_intermediate_symlink_rejected(self):
        directory = self.root / 'source-copy'
        directory.mkdir()
        (directory / 'audit.py').write_text('# test\n')
        (self.root / 'source-link').symlink_to(directory, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'missing or linked evidence source'):
            file_at(self.root, 'source-link/audit.py')

    def test_symlinked_live_source_rejected(self):
        name = 'experiments/sdf_inventory/audit.py'
        original = (self.root / name).read_bytes()
        old = hashlib.sha256(original).hexdigest()
        (self.root / 'other.py').write_bytes(original)
        (self.root / name).unlink()
        (self.root / name).symlink_to(self.root / 'other.py')
        with self.assertRaisesRegex(ValueError, 'missing or linked evidence source'):
            compare_source(self.root, name, old, validate_policy(self.root))


if __name__ == '__main__':
    unittest.main()
