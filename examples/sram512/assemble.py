# SPDX-License-Identifier: Apache-2.0
"""Assemble the five registered firmware images and verify their exact contents."""

import argparse
import hashlib
from pathlib import Path

from . import can_ack, lin, sd_spi, smbus


# Digests cover the loader images as distributed: one 16-bit word per line,
# written in four lowercase hexadecimal digits and followed by a newline.
IMAGES = (
    (
        "can-sampler.hex",
        can_ack.sampler,
        284,
        "00547e6f7e4aed452d558f935afa7beb64eb38861ca906ac42aa370c1d189158",
    ),
    (
        "can-crc.hex",
        can_ack.crc_checker,
        140,
        "3094e64d165a45348302163ee8f03da28bb9c00e2f494596958090ee7769af18",
    ),
    (
        "sd-spi.hex",
        sd_spi.assemble,
        217,
        "dfc63573d8fd48a7bcbd58c773345bfe294957ef00ccca0b6a5abb92c465a76b",
    ),
    (
        "lin.hex",
        lin.assemble,
        132,
        "0bf666e06629ce4f2d93b080a6332e28e3c10cf7b024bb75d139db2ddcd7f0c2",
    ),
    (
        "smbus.hex",
        smbus.assemble,
        132,
        "1138a350b46b2d08f682c3a705d1c765db2edf8a290558ff3b27ddd881e26200",
    ),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="directory for the five checked HEX files",
    )
    output = parser.parse_args().output
    images = {}
    for filename, assemble, expected_words, expected_hash in IMAGES:
        words = assemble().words
        data = "".join(f"{word:04x}\n" for word in words).encode("ascii")
        digest = hashlib.sha256(data).hexdigest()
        if len(words) != expected_words or digest != expected_hash:
            raise SystemExit(
                f"{filename}: got {len(words)} words, sha256={digest}; "
                f"expected {expected_words} words, sha256={expected_hash}"
            )
        images[filename] = data
        print(f"{filename:16} {len(words):3} words  {digest}")

    output.mkdir(parents=True, exist_ok=True)
    for filename, data in images.items():
        (output / filename).write_bytes(data)


if __name__ == "__main__":
    main()
