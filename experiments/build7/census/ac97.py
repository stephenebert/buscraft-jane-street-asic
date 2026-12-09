"""Two AC-link output frames at 12.5 MHz BIT_CLK (48.828125 kHz frames).

TAG 0x9000 designates slot 3, front left, as valid. x is its high byte.
Other bits are zero. Precompute TAG/sample bits and count repeated zeros.
Uses libsigrokdecode ac97 framing. Simulated clock and data together,
without a codec. Four clocks/bit is 1.73% above nominal 12.288 MHz.
"""
from .interface import dual, op, delay


END_NS = 44_000


def _bit(p, sync, data, count=None):
    v = sync | (data << 2)
    p.emit(op.out(2 | v), op.wait(0), op.out(v),
           op.count(count) if count else op.wait(0))


def _zeros(p, label):
    p.label(label)
    p.emit(op.out(2), op.wait(0), op.out(0))
    p.branch('loop', label)


def _emit(p, x, prefix):
    delay(p, 16)
    _bit(p, 0, 0)
    _bit(p, 1, 0)  # SYNC rises one bit before TAG.
    for frame in range(2):
        for i in range(15, -1, -1):
            _bit(p, int(i > 0), (0x9000 >> i) & 1, 40 if i == 0 else None)
        _zeros(p, prefix + 'cmd' + str(frame))  # Slots 1 and 2.
        for i in range(7, -1, -1):
            _bit(p, 0, (x >> i) & 1, 191 if i == 0 else None)
        _zeros(p, prefix + 'pad' + str(frame))
        _bit(p, int(frame == 0), 0)
    p.emit(op.out(2))  # End of final bit cell.


def build(a, b):
    return dual(a, b, 7, 0, _emit)
