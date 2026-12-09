# SPDX-License-Identifier: Apache-2.0
"""Keep retained evidence immutable while allowing five live documents to evolve.

The submission index pins the additive policy file. That policy binds this helper,
its tests, and exactly three revised restoration wrappers; it is not a general source
replacement mechanism. Historical archives and wrapper members remain fixed here.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import tarfile

POLICY_PATH = 'results/evidence_source_policy.json'
DOCUMENTATION_SOURCES = frozenset({
    'LICENSE', 'NOTICE', 'docs/io-timing-envelope.md',
    'experiments/io_timing_envelope/README.md',
    'experiments/sdf_inventory/README.md',
})
POLICY_SOURCES = frozenset({'tools/evidence_source_policy.py', 'test/test_evidence_source_policy.py'})
RETAINED = {
    'experiments/clock_envelope/restore.py': {
        'archive': 'results/io_timing_envelope_followup_evidence.tar.gz',
        'archive_sha256': '7f021916124a431842adb21551df2d183384ae01659c642ec294e845e4ea50a4',
        'archive_bytes': 54739,
        'member': 'source/experiments/clock_envelope/restore.py',
        'archived_sha256': 'cab9414116673c5018cd432c158684d9c5806f1692e67ef929cc38438fbedcb1',
    },
    'experiments/io_timing_envelope/restore.py': {
        'archive': 'results/io_timing_envelope_followup_evidence.tar.gz',
        'archive_sha256': '7f021916124a431842adb21551df2d183384ae01659c642ec294e845e4ea50a4',
        'archive_bytes': 54739,
        'member': 'source/experiments/io_timing_envelope/restore.py',
        'archived_sha256': '8afa1afef3ace1ddc6654a7e9ed2c3679e6ec337ef8209df95bf52d6823db649',
    },
    'experiments/sdf_inventory/verify.py': {
        'archive': 'results/sdf_inventory_followup_evidence.tar.gz',
        'archive_sha256': '0ca1987257e5063bcf874f52fe14d295ab130c603cabc7b69453b6ba3757efac',
        'archive_bytes': 25786,
        'member': 'auditor/verify.py',
        'archived_sha256': '09598f1a28c88b21f1aa98edc8be47602a07812745d836088a265f951b5652d0',
    },
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def file_at(root, name):
    relative = PurePosixPath(name)
    require(bool(name) and '\\' not in name and '\x00' not in name
            and not relative.is_absolute() and '..' not in relative.parts
            and str(relative) == name, 'unsafe evidence source path: ' + name)
    path = root
    for part in relative.parts:
        path = path / part
        require(not path.is_symlink(), 'missing or linked evidence source: ' + name)
    require(path.is_file(), 'missing or linked evidence source: ' + name)
    require(root in path.resolve().parents, 'evidence source escapes checkout: ' + name)
    return path


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'duplicate evidence policy key: ' + key)
        result[key] = value
    return result


def validate_policy(root):
    """Validate the indexed policy and its exact current and retained source bytes."""
    root = Path(root).resolve()
    policy = json.loads(file_at(root, POLICY_PATH).read_text(), object_pairs_hook=unique_object)
    require(set(policy) == {'schema', 'documentation_sources', 'retained', 'current_sha256'},
            'evidence source policy fields differ')
    require(policy['schema'] == 'retained-evidence-source-policy-v1', 'evidence source policy schema differs')
    require(policy['documentation_sources'] == sorted(DOCUMENTATION_SOURCES),
            'evidence documentation policy differs')
    require(policy['retained'] == RETAINED, 'retained evidence policy differs')
    expected = POLICY_SOURCES | set(RETAINED)
    require(set(policy['current_sha256']) == expected, 'approved evidence source set differs')
    for name, expected_hash in policy['current_sha256'].items():
        require(isinstance(expected_hash, str) and re.fullmatch(r'[0-9a-f]{64}', expected_hash)
                and digest(file_at(root, name)) == expected_hash,
                'approved evidence source hash differs: ' + name)
    for record in RETAINED.values():
        archive = file_at(root, record['archive'])
        require(archive.stat().st_size == record['archive_bytes'] and digest(archive) == record['archive_sha256'],
                'retained policy archive differs: ' + record['archive'])
        with tarfile.open(archive, 'r:gz') as bundle:
            matches = [member for member in bundle.getmembers() if member.name == record['member']]
            require(len(matches) == 1 and matches[0].isfile(), 'retained policy member differs')
            require(hashlib.sha256(bundle.extractfile(matches[0]).read()).hexdigest() == record['archived_sha256'],
                    'retained policy member hash differs')
    return policy


def compare_source(root, path, archived_sha256, policy):
    """Return a recorded, narrow exception; refuse all other live source drift."""
    current = digest(file_at(Path(root).resolve(), path))
    if path in RETAINED:
        require(archived_sha256 == policy['retained'][path]['archived_sha256'],
                'retained wrapper hash differs: ' + path)
        require(current == policy['current_sha256'][path], 'approved wrapper hash differs: ' + path)
    if current == archived_sha256:
        return None
    if path in DOCUMENTATION_SOURCES:
        kind = 'documentation'
    elif path in RETAINED:
        kind = 'approved_wrapper_update'
    else:
        raise ValueError('current hardware-limit checker/source differs: ' + path)
    return dict(path=path, archived_sha256=archived_sha256, current_sha256=current, kind=kind)
