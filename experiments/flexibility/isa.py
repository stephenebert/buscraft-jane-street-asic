# SPDX-License-Identifier: Apache-2.0
"""128-word assembler for the experimental two-engine candidate only.

Nonbranch instructions retain the production helpers unchanged. JMP and LOOP
have seven-bit targets. JPIN stores target bit 6 in instruction bit 9, leaving
its two-bit pin field at bits 7:6 and level at bit 8. General program generators now accept an explicit flex-v2 profile;
their default remains the 64-word legacy contract. This module is the original
candidate-specific API.
"""
from tools.protocol_program import (
    Assembler as _LegacyAssembler, Program, _integer, _pin, validate_words,
    halt, trap, out, wait, load, copy_rx, shift, count, wait_pin, in_bit,
    skip_ne, direction, pause, limit, set_pin, reverse_byte,
)

__all__ = ['Assembler', 'Program', 'jump', 'loop', 'jump_pin',
           'halt', 'trap', 'out', 'wait', 'load', 'copy_rx', 'shift', 'count',
           'wait_pin', 'in_bit', 'skip_ne', 'direction', 'pause', 'limit',
           'set_pin', 'reverse_byte']


def jump(address):
    return 0x3000 | _integer(address, 0, 127, 'address')


def loop(address):
    return 0x7000 | _integer(address, 0, 127, 'address')


def jump_pin(pin, level, address):
    pin = _pin(pin)
    level = _integer(level, 0, 1, 'level')
    address = _integer(address, 0, 127, 'address')
    return 0xC000 | (pin << 6) | (level << 8) | (address & 63) | ((address >> 6) << 9)


class Assembler(_LegacyAssembler):
    """Production emit/label validation with candidate capacity and fixups."""
    def __init__(self):
        super().__init__("flex-v2")

    def finish(self, *, allow_terminal_pause=False):
        if not 1 <= len(self.words) <= 128:
            raise ValueError('program must contain one through 128 words')
        words = list(self.words)
        for index, opcode, label, pin, level in self.fixups:
            if label not in self.labels:
                raise ValueError('undefined label: ' + label)
            target = self.labels[label]
            if opcode == 'jmp':
                words[index] = jump(target)
            elif opcode == 'loop':
                words[index] = loop(target)
            else:
                words[index] = jump_pin(pin, level, target)
        words = validate_words(words, "flex-v2", labels=self.labels,
                               allow_terminal_pause=allow_terminal_pause)
        return Program(words, dict(self.labels))
