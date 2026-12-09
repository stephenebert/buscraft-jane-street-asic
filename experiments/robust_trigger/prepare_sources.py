#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Download five hash-pinned public Tempo inputs before offline qualification."""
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
    lock_path = Path(__file__).with_name('source-lock.json')
    lock = json.loads(lock_path.read_text())
    for relative, entry in lock['files'].items():
        if not entry['url'].startswith('https://raw.githubusercontent.com/'):
            raise ValueError('Unexpected source URL')
        with urllib.request.urlopen(entry['url'], timeout=30) as response:
            content = response.read()
        if hashlib.sha256(content).hexdigest() != entry['sha256']:
            raise ValueError('Source identity mismatch: ' + relative)
        dest = args.output / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
    (args.output/'source-lock.json').write_bytes(lock_path.read_bytes())
    print(args.output)


if __name__ == '__main__':
    main()
