# SPDX-License-Identifier: Apache-2.0
"""Wire-level questions and expected replies. This module never imports firmware."""
from hashlib import sha256


def bits(x, n):
    return f'{x:0{n}b}'


def crc(value, width, polynomial):
    # Polynomial long division over GF(2), with an all-zero initial remainder.
    dividend = value << width
    for i in reversed(range(value.bit_length())):
        if dividend & (1 << (width + i)):
            dividend ^= ((1 << width) | polynomial) << i
    return dividend


class Peer:
    """UIO0 carries clock and UIO1 carries data. Z means a passive pull-up."""
    def __init__(self, seed, role):
        raw = sha256(seed + b'/' + role.encode()).digest()
        self.payload = raw[:24]
        self.t = 5000 + (3, 7, 13, 17)[raw[24] % 4]
        self.role = role
        self.events = []
        self.samples = []
        self.labels = []
        self.events.append((0, 255 if role == 'i2c' else 254, 1))

    def state(self, clock, host):
        value = 252 | clock | (2 if host != '0' else 0)
        mask = 1 if host == 'z' else 3
        if self.events[-1][0] == self.t:
            self.events.pop()
        self.events.append((self.t, value, mask))

    def cell(self, host='z', reply='z'):
        # Open-drain highs release the line. Other interfaces drive both values.
        od = self.role == 'i2c'
        if host != 'z' and reply != 'z':
            raise ValueError('two drivers requested')
        if od and host == '1':
            host = 'z'
        half = 2000 if self.role == 'sdcard_sd' else 1000
        if od:
            self.state(0, 'z')
            self.t += 400
        self.state(0, host)
        self.t += half
        self.state(1, host)
        self.samples.append((self.t, 'z' if od and reply == '1' else reply))
        self.t += 1100 if od else half

    def send(self, data):
        for b in data:
            self.cell(b)

    def receive(self, data):
        for b in data:
            self.cell('z', b)

    def idle(self, ns=6000):
        self.state(0, 'z')
        self.t += ns

    def finish(self):
        self.t += 5000
        self.state(int(self.role == 'i2c'), 'z')
        return self


def mdio(p):
    def frame(phy, reg, value=None, answer=None):
        p.send('1' * 32 + '01' + ('10' if value is None else '01') + bits(phy, 5) + bits(reg, 5))
        if value is not None:
            p.send('10' + bits(value, 16))
        elif answer is None:
            p.receive('z' * 18)
        else:
            p.receive('z0' + bits(answer, 16))
        p.receive('z')
        p.idle()
        p.labels.append([phy, reg, value, answer])

    regs = [0, 0]
    for i in range(8):
        j = (0, 1, 1, 0, 1, 0, 0, 1)[i]
        regs[j] = int.from_bytes(p.payload[2*i:2*i+2], 'big')
        frame(1, 16+j, regs[j])
        if i in (1, 5):
            frame(2, 16+j, regs[j] ^ 65535)
            frame(2, 18)
        frame(1, 18, answer=regs[0] ^ regs[1])
        if i in (2, 4, 7):
            frame(1, 16+j, answer=regs[j])


def sdcard_sd(p):
    for i, x in enumerate(p.payload[:10]):
        bad = i in (1, 6)
        arg = 0x100 | x
        query = (0x48 << 32) | arg
        reply = (0x08 << 32) | arg
        qcrc = crc(query, 7, 9) ^ (1 if bad else 0)
        p.send(bits(query, 40) + bits(qcrc, 7) + '1')
        p.receive('z'*4)
        p.receive('z'*48 if bad else bits(reply, 40) + bits(crc(reply, 7, 9), 7) + '1')
        p.receive('z'*8)
        p.idle()
        p.labels.append([arg, bad, None if bad else arg])


def i2c(p):
    def start():
        p.state(1, '0')
        p.t += 1200

    def stop():
        p.state(0, 'z')
        p.t += 400
        p.state(0, '0')
        p.t += 1000
        p.state(1, '0')
        p.t += 1100
        p.state(1, 'z')
        p.t += 6000

    def write(x):
        p.send(bits(x, 8))
        p.receive('0')

    for i in range(10):
        x, y = p.payload[2*i:2*i+2]
        if i in (1, 6):
            start()
            p.send(bits(0x66, 8))
            p.receive('z')
            stop()
            p.labels.append(['wrong-address'])
        start()
        for value in (0x64, x, y):
            write(value)
        p.state(0, 'z')
        p.t += 1400
        p.state(1, 'z')
        p.t += 1100
        start()
        write(0x65)
        result = crc((x << 8) | y, 8, 7)
        p.receive(bits(result, 8))
        p.send('1')
        stop()
        p.labels.append([x, y, result])


def swd(p):
    def request(ap, read, addr, data=None):
        control = f'{ap}{read}' + bits(addr >> 2, 2)[::-1]
        p.send('1' + control + str(control.count('1') % 2) + '01')
        p.receive('z')
        if data is None:
            p.receive('010z')  # WAIT with ORUNDETECT off
        else:
            p.receive('100')
            word = bits(data, 32)[::-1] + str(data.bit_count() % 2)
            if read:
                p.receive(word + 'z')
            else:
                p.receive('z')
                p.send(word)
        p.send('0'*8)
        p.idle()
        p.labels.append([ap, read, addr, data])

    request(1, 1, 0)
    for i in range(6):
        value = int.from_bytes(p.payload[4*i:4*i+4], 'little')
        request(1, 0, 0, value)
        request(1, 1, 0, 0)
        request(0, 1, 12, value)


def scenario(role, seed):
    peer = Peer(seed, role)
    {'i2c': i2c, 'mdio': mdio, 'sdcard_sd': sdcard_sd, 'swd': swd}[role](peer)
    return peer.finish()
