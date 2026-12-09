# SPDX-License-Identifier: Apache-2.0
"""Integrity and restoration failures are tested without CAD or Linux runs."""
import copy
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from tools import package_buscraft40 as packet
from tools import run_buscraft40_recovery as recovery


class PacketTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        source = self.root / 'source'
        source.write_bytes(b'#!/bin/sh\necho recorded\n')
        source.chmod(0o755)
        inventory = packet.Inventory()
        inventory.add('project/rootfs/bin/busybox', source)
        inventory.add('source/tool.sh', source)
        inventory.files['project/rootfs/bin/sh'] = dict(type='symlink', target='busybox')
        self.manifest = dict(schema=packet.SCHEMA, baseline_commit=packet.BASELINE, core_sha256=packet.CORE,
            source_commit='1' * 40, physical_archive=dict(name=packet.PHYSICAL_NAME,
            sha256=packet.PHYSICAL_SHA, manifest_sha256=packet.PHYSICAL_MANIFEST_SHA), files=inventory.files)
        self.blobs = inventory.blobs
        self.bundle = self.root / 'bundle.tar.gz'
        packet.write_bundle(self.bundle, self.manifest, self.blobs)

    def rewrite(self, entries):
        target = self.root / 'changed.tar.gz'
        with tarfile.open(target, 'w:gz') as archive:
            for name, data, kind in entries:
                info = tarfile.TarInfo(name)
                info.size, info.type = len(data), kind
                archive.addfile(info, io.BytesIO(data))
        return target

    def entries(self):
        with tarfile.open(self.bundle) as archive:
            return [(m.name, archive.extractfile(m).read(), m.type) for m in archive]

    def test_unique_blob_and_executable_identity(self):
        verified = packet.verify_bundle(self.bundle)
        self.assertEqual(verified, self.manifest)
        self.assertEqual(len(self.entries()), 2)
        self.assertEqual(verified['files']['source/tool.sh']['mode'], 0o755)

    def test_corrupt_missing_duplicate_or_extra_blob_rejected(self):
        entries = self.entries()
        cases = [entries[:1], entries + [entries[-1]],
                 entries + [('unexpected', b'x', tarfile.REGTYPE)],
                 [entries[0], (entries[1][0], b'bad', tarfile.REGTYPE)]]
        for changed in cases:
            with self.subTest(changed=[e[0] for e in changed]):
                with self.assertRaises(ValueError):
                    packet.verify_bundle(self.rewrite(changed))

    def test_duplicate_json_key_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'duplicate JSON'):
            packet.decode('{"files": {}, "files": {}}')

    def test_unsafe_archive_members_and_logical_names_rejected(self):
        for name in ('../outside', '/outside', 'a//b', 'a/../b', 'a\\b'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                packet.safe_name(name)
        entries = self.entries()
        with self.assertRaises(ValueError):
            packet.verify_bundle(self.rewrite(entries + [('blobs/linked', b'', tarfile.SYMTYPE)]))
        manifest = copy.deepcopy(self.manifest)
        manifest['files']['.blobs/collision'] = manifest['files']['source/tool.sh']
        entries[0] = ('manifest.json', packet.encode(manifest), tarfile.REGTYPE)
        with self.assertRaisesRegex(ValueError, 'namespace'):
            packet.verify_bundle(self.rewrite(entries))

    def test_link_escape_chain_and_prefix_collision_rejected(self):
        for target in ('../../source/tool.sh', '/tmp/outside', 'missing', 'sh'):
            files = copy.deepcopy(self.manifest['files'])
            files['project/rootfs/bin/sh']['target'] = target
            with self.subTest(target=target), self.assertRaises(ValueError):
                packet.validate_files(files)
        files = copy.deepcopy(self.manifest['files'])
        files['source/tool.sh/child'] = files['source/tool.sh']
        with self.assertRaisesRegex(ValueError, 'collision'):
            packet.validate_files(files)

    def test_historical_changed_file_or_conflicting_alias_rejected(self):
        inventory = packet.Inventory()
        original = self.root / 'source'
        inventory.add('project/receipt.json', original)
        changed = self.root / 'changed'
        changed.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'conflicting'):
            inventory.add('project/receipt.json', changed)
        with self.assertRaisesRegex(ValueError, 'historical file'):
            inventory.add('project/new.json', changed, dict(bytes=original.stat().st_size, sha256=packet.sha(original)))

    def test_restore_preserves_bytes_and_links_without_aliasing_writes(self):
        # Isolate tiny file restoration from the separately tested physical archive.
        physical_manifest = self.root / 'physical-manifest'
        physical_manifest.write_text('{"schema":"buscraft-evidence-files-v1","files":{}}')
        inventory = packet.Inventory()
        inventory.files = copy.deepcopy(self.manifest['files'])
        inventory.blobs = dict(self.blobs)
        inventory.add('source/results/hardware_margin_20261029_manifest.json', physical_manifest)
        manifest = dict(self.manifest, files=inventory.files)
        bundle = self.root / 'restorable.tar.gz'
        packet.write_bundle(bundle, manifest, inventory.blobs)
        destination = self.root / 'restored'
        with patch.object(packet, 'verify', return_value={'status': 'passed'}), patch.object(packet, 'verify_physical'):
            packet.restore(bundle, self.root / 'unused', destination)
        self.assertEqual((destination / 'source/tool.sh').read_bytes(), (self.root / 'source').read_bytes())
        self.assertTrue((destination / 'project/rootfs/bin/sh').is_symlink())
        (destination / 'source/tool.sh').write_bytes(b'new user edit')
        self.assertEqual((destination / 'project/rootfs/bin/busybox').read_bytes(), (self.root / 'source').read_bytes())
        with self.assertRaisesRegex(ValueError, 'new output'):
            packet.restore(bundle, self.root / 'unused', destination)
        linked = self.root / 'linked'
        linked.symlink_to(destination, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'parent'):
            packet.restore(bundle, self.root / 'unused', linked / 'nested')

    def test_qualified_archive_checks_members_and_compact_content(self):
        data = b'{"CLOCK_PERIOD": 25}\n'
        archive = self.root / 'physical.tar.gz'
        value = hashlib.sha256(data).hexdigest()
        manifest = dict(schema='buscraft-evidence-files-v1', files={
            'project/config.json': dict(bytes=len(data), sha256=value)})
        manifest_bytes = packet.encode(manifest)
        with tarfile.open(archive, 'w:gz') as tar:
            packet.tar_bytes(tar, 'project/config.json', data)
            packet.tar_bytes(tar, 'manifest.json', manifest_bytes)
        binding = dict(members={'config': dict(archive_member='project/config.json', bytes=len(data),
                                              sha256=value, content={'CLOCK_PERIOD':25})})
        with patch.object(packet, 'PHYSICAL_SHA', packet.sha(archive)), \
             patch.object(packet, 'PHYSICAL_MANIFEST_SHA', hashlib.sha256(manifest_bytes).hexdigest()):
            packet.verify_physical(archive, manifest, binding=binding)
            binding['members']['config']['content']['CLOCK_PERIOD'] = 50
            with self.assertRaisesRegex(ValueError, 'compact'):
                packet.verify_physical(archive, manifest, binding=binding)
            manifest['files']['project/missing'] = dict(bytes=1, sha256='0'*64)
            with self.assertRaisesRegex(ValueError, 'manifest differs'):
                packet.verify_physical(archive, manifest)

    def test_recovery_command_has_no_volume_or_network_and_exact_image(self):
        commands = dict(recovery.commands(Path('/source'), Path('/output'), Path('/deps'), 'unix:///local.sock'))
        run = commands['linux-and-uart']
        self.assertEqual(run[:3], ['docker', '--host', 'unix:///local.sock'])
        self.assertEqual(run[run.index('--network') + 1], 'none')
        self.assertIn(packet.LINUX_IMAGE, run)
        self.assertTrue(any('source=/deps,target=/artifacts,readonly' in x for x in run))
        self.assertFalse(any('type=volume' in x or '/kernel-work' in x for x in run))
        self.assertIn('/output/audit.json', commands['independent-audit'])

    def test_coherent_historical_rewrite_cannot_replace_original_identity(self):
        name = 'build/original/manifest.json'
        old = {'files': {'build/original/raw.csv': {'bytes': 3, 'sha256': hashlib.sha256(b'old').hexdigest()}}}
        encoded = packet.encode(old)
        value = hashlib.sha256(encoded).hexdigest()
        files = {'project/' + name: {'sha256': value}, 'project/build/original/raw.csv':
                 {'type': 'file', 'bytes': 3, 'sha256': hashlib.sha256(b'old').hexdigest()}}
        with patch.object(packet, 'MANIFESTS', {name: value}):
            packet.verify_historical(files, {value: encoded})
            files['project/build/original/raw.csv']['sha256'] = hashlib.sha256(b'new').hexdigest()
            with self.assertRaisesRegex(ValueError, 'original evidence bytes'):
                packet.verify_historical(files, {value: encoded})

    def test_coherent_core_config_or_metadata_rewrite_rejected(self):
        reference = json.loads((Path(__file__).resolve().parents[1] /
                                'results/buscraft40_build_binding.json').read_text())
        files = {'source/src/' + n: {'sha256': h} for n, h in packet.RTL.items()}
        for role in ('physical_record', 'physical_manifest'):
            item = reference[role]
            files['source/' + item['path']] = {'sha256': item['sha256']}
        generated = {'DESIGN_NAME', 'VERILOG_FILES', 'DIE_AREA', 'FP_DEF_TEMPLATE',
                     'VDD_PIN', 'GND_PIN', 'RT_MAX_LAYER'}
        docs = {'source/info.yaml': copy.deepcopy(reference['members']['metadata']['content']),
                'source/src/config.json': {k:v for k,v in reference['members']['config']['content'].items()
                                          if k not in generated}}
        data = {}
        for name, doc in docs.items():
            value = hashlib.sha256(packet.encode(doc)).hexdigest()
            files[name], data[value] = {'sha256': value}, packet.encode(doc)
        packet.verify_build_sources(files, data, reference)
        files['source/src/flex_core.v']['sha256'] = 'f'*64
        with self.assertRaisesRegex(ValueError, 'packaged RTL'):
            packet.verify_build_sources(files, data, reference)
        files['source/src/flex_core.v']['sha256'] = packet.CORE
        for name, key in [('source/src/config.json', 'CLOCK_PERIOD'), ('source/info.yaml', 'project')]:
            bad = copy.deepcopy(docs[name])
            if key == 'project':
                bad[key]['clock_hz'] = 20_000_000
            else:
                bad[key] = 50
            digest = files[name]['sha256']
            data[digest] = packet.encode(bad)
            with self.assertRaisesRegex(ValueError, 'packaged'):
                packet.verify_build_sources(files, data, reference)
            data[digest] = packet.encode(docs[name])


if __name__ == '__main__':
    unittest.main()
