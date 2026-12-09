# SPDX-License-Identifier: Apache-2.0
"""Verify the original registration commit IDs against files in this snapshot."""
from datetime import datetime, timezone
from hashlib import sha1
import json
from pathlib import PurePosixPath

from . import draw, run
from ..blind.run import ROOT, require

REGISTRATIONS = {
    'draw': '83f7d21f62fbcefe4dc4e0928e8d58f1cff62057',
    'inputs': '287ac16dabebbed930870987df2dea055d1c0bf8',
}


def git_id(kind, data):
    header = f'{kind} {len(data)}\0'.encode('ascii')
    return sha1(header + data).hexdigest()


def checked_trees(proof):
    """Rebuild Git's binary tree entries in their original order."""
    trees = {}
    for tree_id, rows in proof['trees'].items():
        payload = bytearray()
        entries = {}
        for row in rows:
            mode, child, name = row.split(' ', 2)
            payload.extend(f'{mode} {name}\0'.encode() + bytes.fromhex(child))
            entries[name] = (mode, child)
        require(git_id('tree', payload) == tree_id, f'tree mismatch: {tree_id}')
        trees[tree_id] = entries
    return trees


def checked_root(proof, name, record):
    commit = REGISTRATIONS[name]
    require(record['activity']['after'] == commit, f'{name} registration ID')
    text = proof['commits'][commit]
    require(git_id('commit', text.encode()) == commit, f'commit mismatch: {commit}')
    headers = text.split('\n\n', 1)[0].splitlines()
    if name == 'inputs':
        parents = [line[7:] for line in headers if line.startswith('parent ')]
        require(parents == [REGISTRATIONS['draw']], 'registration parent')
    require(headers[0].startswith('tree '), 'missing root tree')
    return headers[0][5:]


def check_file(trees, root, path, data):
    """Follow the historical commit's directory names to its file hash."""
    directory = root
    for name in path.parts[:-1]:
        mode, directory = trees[directory][name]
        require(mode == '40000', f'expected directory: {name}')
    mode, expected = trees[directory][path.name]
    require(mode in ('100644', '100755') and git_id('blob', data) == expected,
            f'registered file mismatch: {path}')


def original_runner(current):
    """Reverse the single archived-manual lookup before hashing the hand-in."""
    old = b'        require(digest((rig.ROOT/path).read_bytes()) == expected, path)'
    new = (b"        source = draw.HERE/'isa-at-draw.md.txt' if path == 'docs/isa.md' else rig.ROOT/path\n"
           b'        require(digest(source.read_bytes()) == expected, path)')
    require(current.count(new) == 1, 'missing archived manual lookup')
    return current.replace(new, old)


def main():
    run.registration()
    roles = draw.selection()
    draw.trials()
    proof = json.loads((draw.HERE/'registration-proof.json').read_bytes())
    trees = checked_trees(proof)
    here = PurePosixPath(draw.HERE.relative_to(ROOT).as_posix())
    manifest = here/'registered.sha256'
    paths = [PurePosixPath(row.split(None, 1)[1])
             for row in (ROOT/manifest).read_text().splitlines()]
    paths.append(manifest)
    for name, commit in REGISTRATIONS.items():
        record = json.loads((draw.HERE/(name+'.json')).read_bytes())
        root = checked_root(proof, name, record)
        if name == 'inputs':
            paths.extend(here/f for f in ('draw.json', 'handins.json', *(r+'.py' for r in roles)))
            runner = here/'run.py'
            check_file(trees, root, runner, original_runner((ROOT/runner).read_bytes()))
            print('Runner matches the hand-in apart from the archived manual lookup.')
        for path in paths:
            source = draw.HERE/'isa-at-draw.md.txt' if str(path) == 'docs/isa.md' else ROOT/path
            check_file(trees, root, path, source.read_bytes())
        epoch = 1692803367 + 3*(record['responses'][0]['round']-1)
        when = datetime.fromtimestamp(epoch, timezone.utc)
        print(commit, record['activity']['timestamp'], '→', when.isoformat(), len(paths), 'unchanged files')
    print('Verified the original commit contents and the direct parent link between registrations.')
    print('Registration times come from archived GitHub branch activity.')


if __name__ == '__main__':
    main()
