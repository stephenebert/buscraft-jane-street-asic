# SPDX-License-Identifier: Apache-2.0
"""Optional pairing check for the archived, unchained drand quicknet round (py-ecc 8)."""
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

from py_ecc.bls.g2_primitives import subgroup_check
from py_ecc.bls.hash_to_curve import hash_to_G1
from py_ecc.bls.point_compression import decompress_G1, decompress_G2
from py_ecc.optimized_bls12_381 import G2, is_inf, pairing

from .draw import draw

HERE = Path(__file__).resolve().parent
# https://api.drand.sh/v2/beacons/quicknet/info, chain 52db9ba7...c84e971.
KEY = ('83cf0f2896adee7eb8b5f01fcad3912212c437e0073e911fb90022d3e760183c'
       '8c4b450b6a0a6c3ac6a5776a2d1064510d1fec758c921cc22b0e17e63aaf4bcb'
       '5ed66304de9cf809bd274ca73bab4af5a6e9c76a4bc09e76eae8991ef5ece45a')
DOMAIN = b'BLS_SIG_BLS12381G1_XMD:SHA-256_SSWU_RO_NUL_'


def verify(key_hex, signature, number):
    key = decompress_G2((int(key_hex[:96], 16), int(key_hex[96:], 16)))
    sig = decompress_G1(int(signature, 16))
    if any(is_inf(p) or not subgroup_check(p) for p in (key, sig)):
        raise ValueError('invalid group element')
    message = sha256(number.to_bytes(8, 'big')).digest()
    return pairing(key, hash_to_G1(message, DOMAIN, sha256)) == pairing(G2, sig)


def main():
    b = json.loads((HERE / 'beacon.json').read_text())
    rnd = json.loads((HERE / 'round.json').read_text())
    result = draw([r['response'] for r in b['responses']])
    issued = 1692803367 + 3 * (rnd['round'] - 1)
    created = datetime.fromisoformat(b['registration_activity']['timestamp'].replace('Z', '+00:00'))
    if result != b['draw'] or issued != rnd['scheduled_epoch'] or created.timestamp() >= issued:
        raise ValueError('inconsistent registration or draw')
    signature = b['responses'][0]['response']['signature']
    if not verify(KEY, signature, rnd['round']) or verify(KEY, signature, rnd['round'] + 1):
        raise ValueError('signature or wrong-round control failed')
    print('PASS quicknet signature and adjacent-round negative control', result)


if __name__ == '__main__':
    main()
