"""Two private firmware images. The observer's image is fixed for every payload."""
from tools import protocol_program as op
from tools.hardware_profile import WIDE


def target(first, second):
    p = op.Assembler(WIDE)
    p.emit(op.out(0), op.direction(0))

    def hold(sink, ticks):
        p.emit(op.direction(sink), op.wait(ticks - 2))

    for name, data in (('first', first), ('again', second)):
        if not isinstance(data, bytes) or len(data) != 5:
            raise ValueError('each DHT frame must be exactly five bytes')
        p.label(name)
        # Trigger on high, low, release. Hardware synchronizes the pin.
        p.emit(op.wait_pin(0,1), op.wait_pin(0,0), op.wait_pin(0,1), op.wait(1496))
        hold(1, 4000)
        hold(0, 4000)
        for byte in data:
            for bit in range(7, -1, -1):
                hold(1, 2500)
                hold(0, 3500 if byte & (1 << bit) else 1300)
        hold(1, 2500)
        p.emit(op.direction(0))
    p.branch('jmp', 'again')
    return p.finish().words


def observer():
    # Route 0xba90 gives logical pin 0 passive access to UIO0 and maps
    # logical pins 1, 2, 3 onto driven UIO1, UIO2, UIO3 respectively.
    qualified, armed, repeat = 2, 4, 8
    p = op.Assembler(WIDE)
    p.emit(op.out(0), op.direction(qualified | armed | repeat))
    for tag, flags in (('first', qualified), ('again', qualified | repeat)):
        p.label(tag)
        p.emit(op.out(armed), op.wait_pin(0,0), op.out(0), op.count(50))
        p.label(tag + '_sample')
        # Fifty samples at 100 clock intervals. Reject highs during
        # qualification. All expected target lows last 80 us or less.
        p.emit(op.wait(97))
        p.branch('jpin', tag, 0, 1)
        p.branch('loop', tag + '_sample')
        p.emit(op.out(flags), op.wait_pin(0,1), op.out(0))
        # Observe one acknowledgement, 40 data lows and the terminal low.
        # Each iteration requires both a low and its release on the wire.
        p.emit(op.count(42))
        p.label(tag + '_pulse')
        p.emit(op.wait_pin(0,0), op.wait_pin(0,1))
        p.branch('loop', tag + '_pulse')
    p.branch('jmp', 'again')
    return p.finish().words
