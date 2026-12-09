# SPDX-License-Identifier: Apache-2.0
"""Portable tool lookup and exact retained inputs for current replay entrypoints."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess

BASELINE = '9c9ca33e41893ab51810c647d0118c54be37b3cf'
BASELINE_RTL = {
    'flex_core.v': ('experiments/hardware_extension/rtl/flex_core.v',
        'ac574a7a398fe23e1d275e266706a111628ce7dc7665e4f739ff42d31acedb39'),
    'flex_loader.v': ('experiments/pin_routing/rtl/flex_loader.v',
        '0b34b801d3210a68643392accc79639e2faf9344462176c67f2308faefbd8325'),
    'flex_top.v': ('experiments/pin_routing/rtl/flex_top.v',
        '6906ac6fb0fbe0c8b65195696c17b34e1466e9298a302970d2ad0766a8258c46'),
}

FROZEN = '39baefd6d366a2acd9d109141b951e8599530738'
FROZEN_RTL = dict(BASELINE_RTL, **{'flex_core.v': (
    'experiments/flexibility/rtl/flex_core.v',
    '8ffedc8c030ec2a359e9e01a57338cd41f1ef5a5303fe4ae8c0c301b32d704e4')})


def executable(value):
    """Resolve PATH commands and explicit paths before creating a replay output."""
    found = shutil.which(str(value))
    if found is None:
        raise ValueError('Required executable not found: %s; install it on PATH or pass its explicit tool option' % value)
    # Keep wrappers/symlinks as selected; resolving symlinks can change tool behavior.
    return Path(found).absolute()


def source_commit(root):
    """An exported tree has file hashes, never an invented commit identity."""
    root = Path(root).resolve()
    if not (root / '.git').exists():
        return None
    env = {name: value for name, value in os.environ.items() if not name.startswith('GIT_')}
    try:
        top = subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], cwd=root,
                                      env=env, stderr=subprocess.DEVNULL, text=True).strip()
        if Path(top).resolve() != root:
            raise ValueError('Git root is not the execution source root')
        return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root,
                                       env=env, stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError('Cannot read this checkout commit identity') from error


def require_checkout(root, purpose):
    if source_commit(root) is None:
        raise ValueError(purpose + ' requires a full git clone; source ZIPs have no checkout history. '
                         'Clone the repository and rerun this command there.')


def baseline_rtl(root, name, files=BASELINE_RTL):
    """Read the separately retained, hash-pinned baseline shipped in source ZIPs."""
    relative, expected = files[Path(name).name]
    data = (root / relative).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('Retained baseline RTL changed: ' + relative)
    return data


def revision_rtl(root, revision, name):
    if revision == BASELINE:
        return baseline_rtl(root, name)
    if revision == FROZEN:
        return baseline_rtl(root, name, FROZEN_RTL)
    if revision == 'worktree':
        return (root / 'src' / Path(name).name).read_bytes()
    require_checkout(root, 'Selecting an arbitrary historical RTL revision')
    try:
        return subprocess.check_output(['git', 'show', revision + ':src/' + Path(name).name],
                                       cwd=root, stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as error:
        raise ValueError('RTL revision is unavailable; fetch the full repository history: ' + revision) from error
