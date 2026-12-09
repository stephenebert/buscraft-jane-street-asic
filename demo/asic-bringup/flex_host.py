# SPDX-License-Identifier: Apache-2.0
"""Candidate-only synchronous host transport; importing performs no I/O.

Callbacks write the eight UI pins, sample the eight UO pins, and advance/wait
whole core-clock periods. A board implementation must separately establish its
clock, reset, pin directions and electrical ownership. All engine views share
one transport: the request toggle belongs to the chip, not to an engine.
This class is single-owner; callers must serialize operations across threads.
"""


class HostError(RuntimeError):
    pass


class AckTimeout(HostError):
    pass


class CommandRejected(HostError):
    pass


def integer(value, maximum, label):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError('%s must be an integer from 0 through %d' % (label, maximum))
    return value


class Link:
    """Attach after controlled reset and idle REQ=ACK=0; no reset is issued.

    An ACK mismatch/timeout or callback failure invalidates this link. Restore
    controlled reset externally and construct a new link. A rejected command
    with a completed handshake leaves the link usable for selected-engine STOP.
    Discard this object after ANY external reset, deselection or power loss.
    A one-bit ACK cannot detect every reset coinciding with a pending request.
    There is deliberately no implicit global reset that could stop the peer.
    """
    engine_count = 2

    def __init__(self, write_ui, read_uo, advance, ack_clocks=16):
        if not all(callable(f) for f in (write_ui, read_uo, advance)):
            raise ValueError('write_ui, read_uo and advance must be callable')
        if type(ack_clocks) is not int or not 4 <= ack_clocks <= 256:
            raise ValueError('ack_clocks must be 4 through 256')
        self.write_ui, self.read_uo, self.advance = write_ui, read_uo, advance
        self.ack_clocks = ack_clocks
        self.request = 0
        self.valid = True
        self.frames = 0
        self.commands = 0

    def engine(self, index):
        return Engine(self, integer(index, 1, 'engine'))

    def _sample(self):
        return integer(int(self.read_uo()), 255, 'UO sample')

    def _frame(self, engine, transport, nibble):
        integer(engine, 1, 'engine')
        integer(transport, 3, 'transport')
        integer(nibble, 15, 'nibble')
        if not self.valid:
            raise HostError('link invalid; controlled reset and a new Link are required')
        try:
            if self._sample() & 1 != self.request:
                raise HostError('ACK differs from previous request')
            fields = (nibble << 4) | (engine << 3) | (transport << 1)
            self.write_ui(fields | self.request)
            self.advance(2)  # at least one full period, including edge-quantized backends
            self.request ^= 1
            self.write_ui(fields | self.request)
            for _ in range(self.ack_clocks):
                self.advance(1)
                raw = self._sample()
                if raw & 1 == self.request:
                    # ACK and data launch on the same ASIC edge. Sample data
                    # separately after observing ACK, then confirm framing.
                    raw = self._sample()
                    if raw & 1 != self.request:
                        raise HostError('ACK changed during response sampling')
                    self.frames += 1
                    return raw
            raise AckTimeout('ACK timeout after %d core clocks' % self.ack_clocks)
        except BaseException:
            # A caught operator interruption can leave a partial frame.
            # Invalidate without retrying or resetting the shared chip.
            self.valid = False
            raise

    def _command(self, engine, operation, byte):
        integer(engine, self.engine_count - 1, 'engine')
        integer(operation, 3, 'operation')
        integer(byte, 255, 'byte')
        self._frame(engine, 0, byte & 15)
        self._frame(engine, 1, byte >> 4)
        raw = self._frame(engine, 2, operation)
        self.commands += 1
        if raw & 128:
            raise CommandRejected('engine %d rejected command or has an execution fault' % engine)
        return raw


class Engine:
    engine_count = 2

    def __init__(self, link, index):
        self.link, self.index = link, integer(index, self.engine_count - 1, 'engine')

    def _command(self, operation, byte):
        return self.link._command(self.index, operation, byte)

    def stop(self):
        raw = self._command(3, 0)
        if raw & 224:
            raise CommandRejected('STOP did not leave selected engine idle')
        return raw

    def replace(self, words):
        """Prevalidate the complete image, then STOP/CLEAR/load this engine.

        This low-level compatibility operation checks ACKs only. Diagnostic
        Engine.replace_verified adds identity and complete RAM readback on
        current hardware. Invalid images produce no I/O; the peer is not stopped.
        """
        if isinstance(words, (list, tuple)):
            if not 1 <= len(words) <= 128:
                raise ValueError('program must have 1 through 128 words')
        else:
            bounded = []
            for word in words:
                if len(bounded) == 128:
                    raise ValueError('program must have 1 through 128 words')
                bounded.append(word)
            words = bounded
        if not 1 <= len(words) <= 128:
            raise ValueError('program must have 1 through 128 words')
        for word in words:
            integer(word, 65535, 'instruction')
        words = tuple(words)
        if any(0x8100 <= word <= 0x811f for word in words):
            require_edge = getattr(self, '_require_edge_shift', None)
            if require_edge is None:
                raise CommandRejected('edge-shift-v1 requires live hardware identification')
            require_edge()
        self.stop()
        self._command(3, 2)
        self._command(0, 0)
        for word in words:
            self._command(1, word & 255)
            self._command(2, word >> 8)
        return {'engine': self.index, 'words_loaded': len(words)}

    def start(self):
        return self._command(3, 1)

    def resume(self):
        return self._command(3, 5)

    def set_tx(self, byte):
        integer(byte, 255, 'TX byte')
        self._command(1, byte)
        return self._command(3, 6)

    def set_pc(self, address):
        integer(address, 127, 'PC')
        self._command(1, address)
        return self._command(3, 7)

    def set_count(self, count):
        integer(count, 255, 'loop count')
        if count == 0:
            raise ValueError('loop count must be 1 through 255')
        self._command(1, count)
        return self._command(3, 8)

    def status(self):
        raw = self.link._frame(self.index, 3, 1)
        bits = (raw >> 1) & 15
        return {'running': bool(raw & 32), 'done': bool(bits & 1),
                'paused': bool(bits & 2), 'fault': bool(bits & 4),
                'loader_error': bool(bits & 8), 'raw': raw}

    def snapshot(self):
        self._command(3, 3)
        raw = self.link._frame(self.index, 3, 0)
        if raw & 128:
            raise CommandRejected('snapshot read rejected or engine faulted')
        low = (raw >> 1) & 15
        high = (self._command(3, 4) >> 1) & 15
        return low | (high << 4)
