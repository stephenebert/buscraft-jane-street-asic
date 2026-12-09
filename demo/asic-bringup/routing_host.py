# SPDX-License-Identifier: Apache-2.0
"""Portable flex-v3 routing helpers over the shared flex transport.

No implicit STOP or reset is performed by configure_pins. Routes reserve output
ownership even when the corresponding engine is idle. Callers serialize complete
operations through one Link, and must explicitly stop the selected engine first.
"""
from flex_host import (
    AckTimeout, CommandRejected, Engine as BaseEngine, HostError,
    Link as BaseLink, integer,
)


class Link(BaseLink):
    def engine(self, index):
        return Engine(self, integer(index, 1, 'engine'))


class Engine(BaseEngine):
    def read_routes(self):
        """Read the four active entries, including while a loader error is set."""
        nibbles = tuple((self.link._frame(self.index, 3, pin + 2) >> 1) & 15
                        for pin in range(4))
        return {'mapping': tuple(value & 7 for value in nibbles),
                'writable_mask': sum(((value >> 3) & 1) << pin
                                     for pin, value in enumerate(nibbles)),
                'nibbles': nibbles}

    def configure_pins(self, mapping, writable_mask):
        """Atomically activate four routes after validating the complete request.

        mapping gives the physical UIO index (0..7) for each logical pin. A bit
        in writable_mask reserves the corresponding physical output. Input-only
        aliases are permitted. Cross-engine ownership is checked atomically by
        the chip. An error leaves active routes unchanged; explicit STOP clears
        the selected loader error and restores shadow entries to active routes.
        Readback confirms the accepted descriptor, not physical wiring.
        """
        mapping, writable_mask = validate_routes(mapping, writable_mask)
        nibbles = tuple(value | (((writable_mask >> pin) & 1) << 3)
                        for pin, value in enumerate(mapping))

        # Arguments above are rejected before any I/O. A state refusal performs
        # only this status read: PAUSE does not count as a stopped engine.
        state = self.status()
        if state['running'] or state['paused']:
            raise CommandRejected('pin configuration requires an already-stopped engine')
        if state['fault'] or state['loader_error']:
            raise CommandRejected('clear selected-engine fault/error with STOP before configuring pins')
        for pin, value in enumerate(nibbles):
            self._command(1, value)
            self._command(3, 0x10 + pin)
        self._command(3, 0x14)
        actual = self.read_routes()
        if actual['nibbles'] != nibbles:
            raise HostError('active pin route readback differs from the committed descriptor')
        return actual


def validate_routes(pin_mapping, writable_mask):
    """Validate the complete physical declaration before any pin I/O."""
    error = 'pin_mapping must contain four physical UIO indices'
    try:
        if isinstance(pin_mapping, (tuple, list)):
            if len(pin_mapping) != 4:
                raise ValueError(error)
        else:
            bounded = []
            for pin in pin_mapping:
                if len(bounded) == 4:
                    raise ValueError(error)
                bounded.append(pin)
            pin_mapping = bounded
    except TypeError:
        raise ValueError(error)
    if len(pin_mapping) != 4:
        raise ValueError(error)
    for value in pin_mapping:
        integer(value, 7, 'physical pin')
    integer(writable_mask, 15, 'writable mask')
    claimed = [value for pin, value in enumerate(pin_mapping)
               if writable_mask & (1 << pin)]
    if len(set(claimed)) != len(claimed):
        raise ValueError('writable logical pins must own distinct physical pins')
    return tuple(pin_mapping), writable_mask
