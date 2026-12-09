# SPDX-License-Identifier: Apache-2.0
"""Acquire a pinned source, recording whether its bytes came from a cache."""
import hashlib
from pathlib import Path
import urllib.request

KERNEL_SHA = 'ed4d93d76fcab65e489069efb987bd0dc375d8a6b6a721a9d4c7e8039389c52c'
MODE = 'verified-source-cache'


def acquire(url, destination, expected, cache):
    destination = Path(destination)
    cached = Path(cache) / expected
    origin = 'verified-cache' if cached.is_file() else 'download'
    if origin == 'verified-cache':
        source = cached.open('rb')
    else:
        source = urllib.request.urlopen(url, timeout=60)
    digest = hashlib.sha256()
    with source, destination.open('xb') as output:
        while True:
            block = source.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
            output.write(block)
    if digest.hexdigest() != expected:
        raise ValueError('Pinned source hash mismatch: ' + url)
    return dict(url=url, sha256=expected, bytes=destination.stat().st_size,
                acquisition=origin)


def policy(schema, fresh, acquisition=None):
    """Keep old fresh receipts strict; cached receipts require their own schema."""
    if schema in ('linux-release-inputs-v1', 'linux-release-reproduction-v1'):
        if fresh is not True or acquisition is not None:
            raise RuntimeError('Original release schema requires fresh source downloads')
        return
    if schema not in ('linux-release-inputs-v2', 'linux-release-reproduction-v2'):
        raise RuntimeError('Unsupported Linux source acquisition schema')
    if fresh is not False or acquisition != dict(mode=MODE, kernel_archive_sha256=KERNEL_SHA):
        raise RuntimeError('Cached source receipt has inconsistent acquisition claims')
