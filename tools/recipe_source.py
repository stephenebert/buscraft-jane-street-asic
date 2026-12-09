# SPDX-License-Identifier: Apache-2.0
"""Fail early when current sources cannot satisfy the frozen recipe auditor."""
import hashlib
from pathlib import Path

from experiments.recipe_preflight.audit import PINNED

QUALIFIED_REVISION = '21fdc313170cb52f362061684a56409275f143d5'


def check_recipe_source(root):
    mismatches = []
    for name, expected in PINNED.items():
        path = Path(root) / name
        if (not path.is_file() or path.is_symlink()
                or hashlib.sha256(path.read_bytes()).hexdigest() != expected):
            mismatches.append(name)
    if mismatches:
        raise ValueError(
            'These sources do not match the frozen recipe qualifier: ' + ', '.join(mismatches)
            + '. No Docker build or simulation has started. Use a separate full-history '
            'checkout at ' + QUALIFIED_REVISION + ' (run `git checkout --detach '
            + QUALIFIED_REVISION + '` inside that separate checkout), then retry there. '
            'Pass absolute --recipe and --candidate paths to test inputs from your working checkout. '
            'Do not change the auditor hashes to accept these sources.')
