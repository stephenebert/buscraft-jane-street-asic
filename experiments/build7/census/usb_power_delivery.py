"""USB PD 2.0 on CC1, about 300.3 kbit/s, no negotiation or response.

Send one unstructured vendor-defined object 123400xx using a synthetic
vendor ID. Precompute header, CRC32, 4b5b and BMC half-symbols per
libsigrokdecode usb_power_delivery/pd.py. Shift each packed octet LSB first
in firmware. Half-symbols are 83 clocks, 85 across octet boundaries.
"""
import zlib
from .interface import dual, delay, op

END_NS = 1_665_000
_CODES = (30, 9, 20, 21, 10, 11, 14, 15, 18, 19, 22, 23, 26, 27, 28, 29)


def _emit(p, x, prefix):
    data = bytes([0x6F, 0x11, x, 0, 0x34, 0x12])
    packet = data + zlib.crc32(data).to_bytes(4, 'little')
    symbols = [24, 24, 24, 17]  # SOP
    for octet in packet:
        symbols.extend((_CODES[octet & 15], _CODES[octet >> 4]))
    symbols.append(13)  # EOP
    bits = [0, 1] * 32
    bits += [(s >> k) & 1 for s in symbols for k in range(5)]
    level = 1
    halves = []
    for bit in bits:
        level ^= 1
        halves.append(level)
        level ^= bit
        halves.append(level)
    halves += [level ^ 1, level ^ 1, 1]  # Close EOP and settle to idle.
    delay(p, 500)
    for start in range(0, len(halves), 8):
        chunk = halves[start:start + 8]
        packed = sum(v << k for k, v in enumerate(chunk))
        p.emit(op.load(packed), op.count(len(chunk)))
        label = prefix + '_' + str(start)
        p.label(label)
        p.emit(op.shift(0))
        delay(p, 81)
        p.branch('loop', label)


def build(a, b):
    return dual(a, b, 1, 1, _emit)
