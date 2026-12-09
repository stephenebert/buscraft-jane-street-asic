# SPDX-License-Identifier: Apache-2.0
"""The GitHub branch creation time fixes each future quicknet round."""
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import json
from ..blind.run import require

HERE = Path(__file__).resolve().parent
ROLES = ('i2c', 'mdio', 'sdcard_sd', 'swd')
EXCLUDED = ('avr_pdi', 'maple_bus', 'ps2', 'stepper_motor', 'tlc5620', 'usb_signalling', 'wiegand')
BRANCH = {'draw': 'study/build7-reactive-plan', 'inputs': 'study/build7-reactive-firmware'}


def number(timestamp):
    epoch = int(datetime.fromisoformat(timestamp.replace('Z', '+00:00')).timestamp())
    return (epoch + 60 - 1692803367 + 2)//3 + 1


def beacon(which, pairing=False):
    record = json.loads((HERE / (which + '.json')).read_text())
    event, replies = record['activity'], record['responses']
    require(event['ref'] == 'refs/heads/' + BRANCH[which] and
            event['activity_type'] == 'branch_creation', 'wrong registration')
    n = number(event['timestamp'])
    signature = replies[0]['signature']
    seed = sha256(bytes.fromhex(signature)).digest()
    require(len(replies) == 2 and len(signature) == 96 and all(
        r['round'] == n and r['signature'] == signature and
        r.get('randomness', seed.hex()) == seed.hex() for r in replies), 'beacon mismatch')
    if pairing:
        from ..blind.verify_beacon import KEY, verify
        require(verify(KEY, signature, n) and not verify(KEY, signature, n+1), 'BLS')
    return seed


def selection(pairing=False):
    catalogue = json.loads((HERE.parent/'census/external/inventory.json').read_text())
    pool = {k for k, v in catalogue.items() if v['status'] == 'eligible'
            and len(v['required']) == 2 and not v['one_of']}
    require(pool == set(ROLES + EXCLUDED), 'catalogue changed')
    seed = beacon('draw', pairing)
    return sorted(ROLES, key=lambda k: (sha256(seed+b':'+k.encode()).digest(), k))[:3]


def trials(pairing=False):
    seed = beacon('inputs', pairing)
    return [seed+bytes([i]) for i in (0, 1)]
