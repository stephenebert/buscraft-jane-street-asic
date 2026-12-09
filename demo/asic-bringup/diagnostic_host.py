# SPDX-License-Identifier: Apache-2.0
"""Opt-in identification and verified uploads for the diagnostic candidate.

No I/O at import. The caller owns clock/reset and serializes the shared Link.
The constants describe the circuit interface, not a measured clock or board.
Older circuits reject these commands; there is no silent unverified fallback.
"""
from routing_host import Link as RoutingLink, Engine as RoutingEngine
from flex_host import HostError, CommandRejected, integer
from hardware_identity import (
    EDGE_IDENTITY, SRAM_IDENTITY, QUAD_IDENTITY, WIDE_IDENTITY, IDENTITY, supports_identity, uses_edge_shift,
)


def checked_words(words, capacity=128):
    """Bound generators before allocation or any device access."""
    error = 'program must have 1 through %d words' % capacity
    if isinstance(words, (tuple, list)):
        if not 1 <= len(words) <= capacity:
            raise ValueError(error)
    else:
        bounded = []
        for word in words:
            if len(bounded) == capacity:
                raise ValueError(error)
            bounded.append(word)
        words = bounded
    if not words:
        raise ValueError(error)
    for word in words:
        integer(word, 65535, 'instruction')
    return tuple(words)


class Link(RoutingLink):
    def engine(self, index):
        return Engine(self, integer(index, 1, 'engine'))


class Engine(RoutingEngine):
    hardware_profile = 'flex-v3'
    quad = False
    wide = False
    program_words = 128
    supported_identities = (IDENTITY, EDGE_IDENTITY)

    def _diagnostic_snapshot(self):
        def read(selector):
            raw = self.link._frame(self.index, 3, selector)
            if raw & 128:
                raise CommandRejected('diagnostic read rejected or engine faulted')
            return (raw >> 1) & 15
        before = read(10)
        if before in (0, 1):
            raise CommandRejected('diagnostic snapshot is absent or malformed; retry after selected STOP')
        if before not in (2, 3):
            raise HostError('diagnostic snapshot is absent or malformed')
        word = 0
        for nibble in range(4):
            word |= read(6 + nibble) << (4 * nibble)
        after = read(10)
        if after != before:
            # State changes clear the snapshot. Other flag/data changes are
            # integrity failures, not a reason to retain start authorization.
            if after in (0, 1):
                raise CommandRejected('diagnostic snapshot changed during read; retry after selected STOP')
            raise HostError('diagnostic snapshot changed during read')
        valid = before == 3
        if not valid and word != 0:
            raise HostError('invalid instruction returned nonzero data')
        return {'word': word, 'valid': valid}

    def identify(self):
        """Read and validate all identity fields on each call; never cache them."""
        result = {}
        for offset, (name, _) in enumerate(IDENTITY):
            self._command(3, 0x20 + offset)
            field = self._diagnostic_snapshot()
            allowed = tuple(identity[offset][1] for identity in self.supported_identities)
            if not field['valid'] or field['word'] not in allowed:
                raise HostError('unsupported hardware identity field: ' + name)
            result[name] = field['word']
        if not supports_identity(result, program_words=self.program_words, quad=self.quad, wide=self.wide):
            raise HostError('unsupported hardware identity: %s' % result)
        return result

    def _require_edge_shift(self):
        identity = self.identify()
        if not supports_identity(identity, require_edge=True, program_words=self.program_words, quad=self.quad, wide=self.wide):
            raise CommandRejected('edge-shift-v1 requires a supported identity with feature bit 0x0020')
        return identity

    def _image_identity(self, words):
        return self._require_edge_shift() if uses_edge_shift(words) else self.identify()

    def _require_stopped(self):
        state = self.status()
        if state['running'] or state['paused']:
            raise CommandRejected('instruction readback requires an already-stopped engine')
        if state['fault'] or state['loader_error']:
            raise CommandRejected('clear selected-engine fault/error with STOP first')

    def _read_instruction(self, address):
        self._command(0, address)
        self._command(3, 0x26)
        return self._diagnostic_snapshot()

    def read_instruction(self, address):
        integer(address, self.program_words - 1, 'instruction address')
        self._require_stopped()
        self.identify()
        return self._read_instruction(address)

    def verify_program(self, words):
        """Check loaded data and the invalid tail, leaving execution stopped."""
        words = checked_words(words, self.program_words)
        self._require_stopped()
        identity = self._image_identity(words)
        for address in range(self.program_words):
            observed = self._read_instruction(address)
            expected = {'word': words[address], 'valid': True} if address < len(words) else {
                'word': 0, 'valid': False}
            if observed != expected:
                raise HostError('instruction readback differs at address %d' % address)
        self._require_stopped()
        return {'engine': self.index, 'words_verified': len(words),
                'slots_verified': self.program_words, 'invalid_tail_verified': self.program_words - len(words),
                'identity': identity}

    def replace_verified(self, words):
        """Identify, replace, and verify. Never START, even after success."""
        words = checked_words(words, self.program_words)
        identity = self._image_identity(words)
        loaded = self.replace(words)
        verified = self.verify_program(words)
        if verified['identity'] != identity:
            raise HostError('hardware identity changed during upload')
        verified['words_loaded'] = loaded['words_loaded']
        return verified


class SramLink(Link):
    """Select the dual-SRAM design through its public pins."""
    def engine(self, index):
        return SramEngine(self, integer(index, 1, 'engine'))


class SramEngine(Engine):
    hardware_profile = 'flex-sram-512'
    program_words = 512
    supported_identities = (SRAM_IDENTITY,)

    def replace(self, words):
        """Identify the SRAM build before writing its instruction store."""
        words = checked_words(words, self.program_words)
        self._image_identity(words)
        self.stop()
        self._command(3, 2)
        self._command(0, 0)
        for word in words:
            self._command(1, word & 255)
            self._command(2, word >> 8)
        return {'engine': self.index, 'words_loaded': len(words)}

    def _read_instruction(self, address):
        if address < 256:
            return super()._read_instruction(address)
        self._command(1, address & 255)
        self._command(3, 0x27)
        self._command(3, 0x26)
        return self._diagnostic_snapshot()

    def set_pc(self, address):
        integer(address, 511, 'program counter')
        if address < 256:
            self._command(1, address)
            return self._command(3, 7)
        self._command(1, address & 255)
        return self._command(3, 0x28)


class QuadLink(SramLink):
    """One REQ toggle and one persistent bank for all four engine views.

    Reset and disable restore bank zero. As with the base Link, discard the
    object after either event. Update the bank cache only on a completed ACK.
    """
    engine_count = 4
    _bank = 0

    def engine(self, index):
        return QuadEngine(self, index)

    def _frame(self, engine, transport, nibble):
        integer(engine, 3, 'engine')
        integer(transport, 3, 'transport')
        integer(nibble, 15, 'nibble')
        if transport == 3 and nibble >= 14:
            raise ValueError('bank selection belongs to the shared link')
        bank, low = engine >> 1, engine & 1
        if bank != self._bank:
            super()._frame(low, 3, 0xE | bank)
            self._bank = bank
        return super()._frame(low, transport, nibble)


class QuadEngine(SramEngine):
    engine_count = 4
    hardware_profile = 'flex-quad-512'
    quad = True
    supported_identities = (QUAD_IDENTITY,)


class WideEngine(QuadEngine):
    hardware_profile = 'flex-quad-wide-v1'
    supported_identities = (WIDE_IDENTITY,)
    wide = True


class WideLink(QuadLink):
    def engine(self, index):
        return WideEngine(self, index)
