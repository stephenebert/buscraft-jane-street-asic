# SPDX-License-Identifier: Apache-2.0
"""Recreate the independently ordered catalogue and, after hand-in, the test values."""
import csv
from hashlib import sha256
import json
from pathlib import Path
from ..blind.verify import check_registration

HERE = Path(__file__).resolve().parent


def load(name):
    return json.loads((HERE/name).read_text())


def roles():
    with (HERE/'roles.tsv').open() as stream:
        rows = {r['id']: r for r in csv.DictReader(stream, delimiter='\t')}
    available = {k for k,v in load('external/inventory.json').items() if v['status']=='eligible'}
    old = set('can i2c jtag mdio ps2 spi uart wiegand'.split())
    excluded = {'lpc','aud','seven_segment','dcf77','swd','onewire_link'}
    if len(available)!=49 or set(rows)!=available-old-excluded or len(rows)!=35:
        raise ValueError('catalogue membership')
    return rows


def order(responses):
    rnd = load('schedule.json')
    signatures = [bytes.fromhex(r['signature']) for r in responses]
    if len(signatures)!=2 or len(set(signatures))!=1 or len(signatures[0])!=48:
        raise ValueError('disagreeing signatures')
    seed = sha256(signatures[0]).digest()
    if any(r['round']!=rnd['round'] or r.get('randomness',seed.hex())!=seed.hex() for r in responses):
        raise ValueError('unexpected round or randomness')
    return sorted(roles(), key=lambda k: (sha256(seed+b':'+k.encode()).digest(),k))


def verify(pairing=False):
    data = load('beacon.json')
    schedule = load('schedule.json')
    check_registration(data['activity']['timestamp'],schedule)
    replies = data['responses']
    ids = order(replies)
    if ids!=data['order']:
        raise ValueError('incorrect draw')
    if pairing:
        from ..blind.verify_beacon import verify as signature_check, KEY
        sig = replies[0]['signature']
        n = schedule['round']
        if not signature_check(KEY,sig,n) or signature_check(KEY,sig,n+1):
            raise ValueError('beacon signature check')
    return ids


def values(key, role):
    if sha256(key).hexdigest()!=load('schedule.json')['key_sha256']:
        raise ValueError('test seed commitment')
    def distinct(x):
        return all(x % m != a % m for m in (8,10,16,61,64))
    a = sha256(key+b':'+role.encode()).digest()[0]
    b = next(x for x in sha256(key+b'/'+role.encode()).digest() if distinct(x))
    return a,b


if __name__=='__main__':
    import sys
    ids = verify('--pairing' in sys.argv)
    print('Draw:', ', '.join(ids[:30]))
    print('Extension:', ', '.join(ids[30:]))
