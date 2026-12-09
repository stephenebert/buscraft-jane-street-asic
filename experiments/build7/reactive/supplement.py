# SPDX-License-Identifier: Apache-2.0
"""Post-registration probes. Never used to change the registered score."""
import argparse
import json
import os
from pathlib import Path
from . import peer, grade, run, draw
from ..blind import run as rig
from ..blind.run import require

ROLES = ('i2c', 'sdcard_sd', 'mdio')
MODELS = ('rtl', 'gates')
OUT = run.RESULTS / 'supplement'


def crc(data, width, poly):
    """Independent serial recurrence for the fixture's zero-initialized CRCs."""
    c = 0
    for byte in data:
        for bit in range(7, -1, -1):
            feedback = (c >> (width - 1)) ^ ((byte >> bit) & 1)
            c = (c << 1) & ((1 << width) - 1)
            if feedback:
                c ^= poly
    return c


def check_crc():
    for n in range(65536):
        require(crc(n.to_bytes(2, 'big'), 8, 7) == peer.crc(n, 8, 7), 'CRC-8 disagreement')
    for header in (0x48, 0x08):
        for x in range(256):
            data = bytes((header, 0, 0, 1, x))
            require(crc(data, 7, 9) == peer.crc(int.from_bytes(data, 'big'), 7, 9),
                    'CRC-7 disagreement')


def packet(header, x, error=0):
    data = bytes((header, 0, 0, 1, x))
    return ''.join(f'{b:08b}' for b in data) + f'{crc(data, 7, 9) ^ error:07b}1'


def scenario(role):
    p = peer.Peer(b'supplement-1', role)
    if role == 'sdcard_sd':
        # Each invalid request and its valid twin have identical arguments.
        for i, x in enumerate((0xaa, 0x00, 0xff, 0x80, 0x01, 0x55, 0x39)):
            for mask in (1 << i, 0):
                p.send(packet(0x48, x, mask))
                p.receive('z'*4 + ('z'*48 if mask else packet(8, x)) + 'z'*8)
                p.idle()
                p.labels.append([x, mask])
    elif role == 'mdio':
        regs = {16: 0, 17: 0}
        for phy, reg, value in [(1, 16, None), (1, 17, None), (1, 17, 0xabcd),
                                (1, 16, 0x1234), (2, 16, 0xffff), (2, 17, None),
                                (1, 16, None), (1, 17, None), (1, 18, None),
                                (1, 16, 0x8001), (1, 17, None), (1, 16, None),
                                (1, 18, None)]:
            read = value is None
            p.send('1'*32 + '01' + ('10' if read else '01') + f'{phy:05b}{reg:05b}')
            answer = None
            if not read:
                p.send('10' + f'{value:016b}')
                if phy == 1:
                    regs[reg] = value
            elif phy == 1:
                answer = regs.get(reg, regs[16] ^ regs[17])
                p.receive('z0' + f'{answer:016b}')
            else:
                p.receive('z'*18)
            p.receive('z')
            p.idle()
            p.labels.append([phy, reg, value, answer])
    elif role == 'i2c':
        def start():
            p.state(1, '0')
            p.t += 1200

        def rise(data):
            p.state(0, 'z')
            p.t += 400
            p.state(0, data)
            p.t += 1000
            p.state(1, data)
            p.t += 1100

        for pair in [None, (0, 0), (255, 255), None, None, (128, 1), (1, 128), None]:
            start()
            if pair is None:
                p.send('01100110')
                p.receive('z')
                p.labels.append(['wrong-address'])
            else:
                for byte in (0x64, *pair):
                    p.send(f'{byte:08b}')
                    p.receive('0')
                rise('z')
                start()
                p.send('01100101')
                result = crc(pair, 8, 7)
                p.receive('0' + f'{result:08b}')
                p.send('1')
                p.labels.append([*pair, result])
            rise('0')
            p.state(1, 'z')
            p.t += 6000
    else:
        raise ValueError(role)
    return p.finish()


def simulate(role, model, root, physical):
    rig.check_inputs()
    image, record = run.image_for(role)
    folder = root / role / model
    folder.mkdir(parents=True, exist_ok=False)
    (folder/'image.hex').write_text(image)
    (folder/'host.txt').write_text(rig.stimulus_text(scenario(role).events))
    rig.extract_models(physical, folder, model == 'gates')
    rig.simulate(folder, model == 'gates', record['words'])


def audit(p, rows):
    result = grade.score(p, rows)
    fall = None
    delays = []
    boundaries = []
    sampled = {t for t, _ in p.samples}
    for a, b in zip(rows, rows[1:]):
        t, _, _, pads, oe = b
        if a[3] & 1 and not pads & 1:
            fall = t
        if (a[4], a[3] & a[4]) != (oe, pads & oe):
            require(fall is not None and not pads & 1, f'drive change outside low at {t}')
            delays.append(t - fall)
            fall = None  # Reject any second output change in this low interval.
        if p.role == 'i2c':
            if not a[3] & 1 and pads & 1 and t not in sampled:
                require(not oe, f'held SDA on boundary setup at {t}')
            if a[3] & pads & 1 and (a[3] ^ pads) & 2:
                boundaries.append((t, bool(pads & 2)))
    if p.role == 'i2c':
        expected = [(b[0], bool(b[1] & 2)) for a, b in zip(p.events, p.events[1:])
                    if a[1] & b[1] & 1 and (a[1] ^ b[1]) & 2]
        require(boundaries == expected, 'I2C START/Sr/STOP time or direction')
        result.update(starts_including_restarts=sum(not high for _, high in boundaries),
                      stops=sum(high for _, high in boundaries))
    result.update(output_changes=len(delays), fall_to_change_ns=[min(delays), max(delays)])
    return result


def negative_control(p, rows):
    """Construct one high-phase fault outside the original sample windows."""
    bad = rows.copy()
    if p.role == 'i2c':
        # Extend the last ACK into repeated-START setup. Release then creates a STOP.
        sampled = {t for t, _ in p.samples}
        i = next(i for i, (t, _, _, v, _) in enumerate(rows)
                 if i and not rows[i-1][3] & 1 and v & 3 == 3 and t not in sampled)
        t, h, d, v, _ = rows[i]
        require(rows[i-2][4] == 2 and not rows[i-1][4], 'ACK release missing')
        bad[i-1:i+1] = [(t, h, d, v & ~2, 2), (t+400, h, d, v, 0)]
    else:
        # Flip data briefly after the sample hold window, keeping OE asserted.
        i = next(i for i, (_, _, _, v, oe) in enumerate(rows) if v & 1 and oe)
        t, h, d, v, oe = rows[i]
        bad[i+1:i+1] = [(t+200, h, d, v ^ 2, oe), (t+300, h, d, v, oe)]
    grade.check(p, bad)
    try:
        audit(p, bad)
    except ValueError as e:
        require('boundary setup' in str(e) or 'drive change outside low' in str(e), str(e))
        return str(e)
    raise ValueError('accepted high-phase fault')


def inspect(p, paths):
    raw = [path.read_bytes() for path in paths]
    require(raw[0] == raw[1], f'{p.role} pin captures differ')
    # Byte equality makes the pin checks identical for the two models.
    rows = rig.capture(paths[0], p.events)
    result = audit(p, rows)
    result['rejected_high_phase_fault'] = negative_control(p, rows)
    result['pin_sha256'] = {m: rig.digest(data) for m, data in zip(MODELS, raw)}
    return result


def report(primary, extra, save=False):
    run.registration()
    check_crc()
    seeds = draw.trials()
    require(set(draw.selection()) == set(ROLES), 'unexpected draw')
    results = {}
    for role in ROLES:
        image, record = run.image_for(role)
        p = scenario(role)
        host = rig.stimulus_text(p.events)
        paths = [extra/role/m/'pins.csv' for m in MODELS]
        if extra != OUT:
            for path in paths:
                folder = path.parent
                log = (folder/'simulation.log').read_text()
                require(f"verified_words={record['words']} arms=1 engine=0" in log
                        and 'FATAL' not in log and '$finish' in log, 'simulation incomplete')
                require((folder/'image.hex').read_text() == image, 'image changed')
                require((folder/'host.txt').read_text() == host, 'host changed')
        entry = inspect(p, paths)
        entry.update(record, questions=p.labels, peer_sha256=rig.digest(host.encode()))
        entry['registered_timing'] = [
            inspect(peer.scenario(role, seed), [primary/role/str(i)/m/'pins.csv' for m in MODELS])
            for i, seed in enumerate(seeds)]
        results[role] = entry
        print(role, 'supplement and both registered sessions passed',
              [s['fall_to_change_ns'] for s in [entry, *entry['registered_timing']]])
        if save:
            for m, path in zip(MODELS, paths):
                target = OUT/role/m/'pins.csv'
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(path.read_bytes())
    data = dict(clock_hz=50000000, sdf=False, netlist_sha256=rig.FREEZE['files'][rig.NET],
                roles=results)
    if save:
        rig.save(OUT/'result.json', data)
    else:
        require(data == json.loads((OUT/'result.json').read_text()), 'supplement mismatch')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--primary', type=Path, default=run.RESULTS)
    parser.add_argument('--simulate', type=Path, help='fresh scratch directory')
    parser.add_argument('--physical', type=Path, default=os.environ.get('B7_PHYSICAL'))
    args = parser.parse_args()
    if args.simulate:
        if not args.physical:
            parser.error('set B7_PHYSICAL or provide --physical')
        for role in ROLES:
            for model in MODELS:
                simulate(role, model, args.simulate.resolve(), args.physical)
    report(args.primary, args.simulate or OUT)


if __name__ == '__main__':
    main()
