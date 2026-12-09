#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fetch full pinned Linux sources and GPL license before the offline native gate.

The cache names and exact bytes match the historical native.py source contract.
Download preparation is online; compilation and simulation remain separate.
"""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    lock_path = Path(__file__).with_name('native-source-lock.json')
    lock = json.loads(lock_path.read_text())
    receipt = {'schema': 'robust-trigger-native-source-fetch-v1', 'files': {},
               'lock_sha256': hashlib.sha256(lock_path.read_bytes()).hexdigest()}
    for name, entry in lock['files'].items():
        if Path(name).name != name:
            raise ValueError('Expected a plain cache filename')
        prefix = 'https://raw.githubusercontent.com/torvalds/linux/' + entry['revision'] + '/'
        if not entry['url'].startswith(prefix):
            raise ValueError('Unexpected pinned Linux source URL')
        with urllib.request.urlopen(entry['url'], timeout=30) as response:
            content = response.read()
        digest = hashlib.sha256(content).hexdigest()
        if digest != entry['sha256']:
            raise ValueError('Source identity mismatch: ' + name)
        (args.output / name).write_bytes(content)
        receipt['files'][name] = {'url': entry['url'], 'sha256': digest, 'bytes': len(content)}
    (args.output / 'native-source-lock.json').write_bytes(lock_path.read_bytes())
    (args.output / 'fetch-receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(args.output)


if __name__ == '__main__':
    main()
