"""Recompute the prospective draw from the saved quicknet responses, offline."""
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAIRS = [('ds1302', 'mdio'), ('microwire', 'tm1637'), ('i2s', 'sent')]


def draw(replies):
    rnd = json.loads((HERE / 'round.json').read_text())['round']
    if len(replies) != 2 or any(r['round'] != rnd for r in replies):
        raise ValueError('wrong round')
    signatures = [bytes.fromhex(r['signature']) for r in replies]
    if signatures[0] != signatures[1] or len(signatures[0]) != 48:
        raise ValueError('inconsistent quicknet signature')
    seed = sha256(signatures[0]).digest()
    return {'round': rnd, 'randomness': seed.hex(),
            'selected': [pair[(seed[0] >> i) & 1] for i, pair in enumerate(PAIRS)]}


if __name__ == '__main__':
    data = json.loads((HERE / 'beacon.json').read_text())
    result = draw([r['response'] for r in data['responses']])
    if result != data['draw']:
        raise SystemExit('saved result does not match')
    print(json.dumps(result, indent=2))
