# SPDX-License-Identifier: Apache-2.0
"""Bounded protocol double; this is a runtime/heap check, not hardware evidence."""
import gc
import json
import sys
sys.path.insert(0, 'demo/asic-bringup')
from diagnostic_host import Link, IDENTITY, checked_words
from hardware_identity import EDGE_IDENTITY
from flex_host import HostError, CommandRejected


def free():
    return gc.mem_free() if hasattr(gc, 'mem_free') else -1


def check(condition, message):
    if not condition:
        raise AssertionError(message)


class State:
    def __init__(self):
        self.memory = [0] * 128
        self.valid = bytearray(128)
        self.address = self.low_byte = self.byte = self.selector = 0
        self.low_seen = self.high_seen = self.staged = False
        self.running = self.paused = self.error = False
        self.snapshot = self.flags = 0
        self.identity = [expected for _, expected in IDENTITY]
        self.corrupt = 0
        self.expire = False


class BoundedChip:
    def __init__(self):
        self.engines = [State(), State()]
        self.ui = self.ack = self.frames = self.commands = self.starts = 0
        self.min_free = free()

    def write_ui(self, value):
        self.ui = value

    def read_uo(self):
        e = self.engines[(self.ui >> 3) & 1]
        if e.selector == 1:
            nibble = (8 if e.error else 0) | (2 if e.paused else 0)
        elif e.selector == 10:
            nibble = e.flags
        elif 6 <= e.selector <= 9:
            nibble = (e.snapshot >> ((e.selector - 6) * 4)) & 15 if e.flags else 0
        elif 2 <= e.selector <= 5:
            nibble = 8 + ((self.ui >> 3) & 1) * 4 + e.selector - 2
        else:
            nibble = 0
        return self.ack | (nibble << 1) | (32 if e.running else 0) | (64 if e.paused else 0) | (128 if e.error else 0)

    def advance(self, clocks):
        current = free()
        if current >= 0 and current < self.min_free:
            self.min_free = current
        if (self.ui & 1) == self.ack:
            return
        self.ack = self.ui & 1
        self.frames += 1
        e = self.engines[(self.ui >> 3) & 1]
        transport, nibble = (self.ui >> 1) & 3, self.ui >> 4
        if transport == 3:
            if nibble > 10:
                e.error = True; e.flags = 0
            else:
                e.selector = nibble
                if e.expire and nibble == 8:
                    e.flags = 0
            return
        e.flags = 0
        if transport == 0:
            e.byte = nibble; e.low_seen = True; e.high_seen = False
        elif transport == 1:
            if not e.low_seen:
                e.error = True
            else:
                e.byte = (nibble << 4) | (e.byte & 15); e.high_seen = True
        else:
            self.commands += 1
            ready = e.low_seen and e.high_seen and nibble < 4
            e.low_seen = e.high_seen = False
            if not ready:
                e.error = True
            elif nibble == 0:
                if e.running or e.byte > 127:
                    e.error = True
                else:
                    e.address = e.byte; e.staged = False
            elif nibble == 1:
                e.low_byte = e.byte; e.staged = True
            elif nibble == 2:
                if e.running or not e.staged or e.address > 127:
                    e.error = True
                else:
                    e.memory[e.address] = (e.byte << 8) | e.low_byte
                    e.valid[e.address] = 1; e.address += 1; e.staged = False
            else:
                self.control(e)

    def control(self, e):
        command = e.byte
        if command == 0:
            e.running = e.paused = e.error = False
        elif command == 1:
            self.starts += 1; e.running = True
        elif command == 2:
            e.valid[:] = bytes(128); e.address = 0; e.staged = False
        elif 0x20 <= command <= 0x25:
            e.snapshot = e.identity[command - 0x20]; e.flags = 3
        elif command == 0x26:
            if e.running or e.error or e.address > 127:
                e.error = True
            else:
                e.flags = 3 if e.valid[e.address] else 2
                e.snapshot = e.memory[e.address] if e.valid[e.address] else 0
                if e.corrupt == 1 and e.address == 0:
                    e.snapshot ^= 1
                if e.corrupt == 2 and e.address == 127:
                    e.flags = 3
        else:
            e.error = True


def must_raise(kind, action, label):
    try:
        action()
    except kind:
        return
    raise AssertionError(label)


def main():
    gc.collect()
    imported_free = free()
    chip = BoundedChip()
    link = Link(chip.write_ui, chip.read_uo, chip.advance)
    cases = 0
    for number in (0, 1):
        engine = link.engine(number)
        check(engine.hardware_profile == 'flex-v3', 'profile binding')
        check(engine.identify() == dict(IDENTITY), 'identity')
        for length in (1, 53, 128):
            words = tuple(((address * 257) ^ (number * 0x5aa5)) & 65535 for address in range(length))
            receipt = engine.replace_verified(words)
            check(receipt['words_verified'] == length and receipt['slots_verified'] == 128, 'complete verified image')
            check(receipt['invalid_tail_verified'] == 128 - length, 'tail verified')
            check(not engine.status()['running'], 'must stay stopped')
            cases += 1
        engine.replace_verified([0])
        check(engine.read_instruction(0) == {'word': 0, 'valid': True}, 'valid zero')
        check(engine.read_instruction(127) == {'word': 0, 'valid': False}, 'invalid last slot')
        cases += 1
        for paused in (False, True):
            chip.engines[number].running = True
            chip.engines[number].paused = paused
            commands = chip.commands
            must_raise(CommandRejected, lambda: engine.read_instruction(0), 'active read accepted')
            check(chip.commands == commands, 'refusal sent command')
            engine.stop()
            cases += 1
        for mode in (1, 2):
            chip.engines[number].corrupt = mode
            must_raise(HostError, lambda: engine.replace_verified([0]), 'corruption accepted')
            chip.engines[number].corrupt = 0
            cases += 1
        chip.engines[number].expire = True
        must_raise(HostError, engine.identify, 'expired snapshot accepted')
        chip.engines[number].expire = False
        cases += 1
        chip.engines[number].identity[0] ^= 1
        commands = chip.commands
        must_raise(HostError, lambda: engine.replace_verified([0]), 'wrong identity accepted')
        check(chip.commands == commands + 1, 'wrong identity modified program')
        chip.engines[number].identity[0] ^= 1
        cases += 1
        state = chip.engines[number]
        state.running = True
        old_memory = tuple(state.memory)
        for upload in (engine.replace, engine.replace_verified):
            must_raise(CommandRejected, lambda: upload([0x8100, 0]), 'old chip accepted edge-shift')
            check(state.running and tuple(state.memory) == old_memory, 'rejection altered running image')
            cases += 1
        state.identity = [value for _, value in EDGE_IDENTITY]
        receipt = engine.replace_verified([0x811f, 0])
        check(receipt['identity'] == dict(EDGE_IDENTITY) and receipt['slots_verified'] == 128
              and state.memory[0] == 0x811f and not state.running, 'edge image verification')
        state.identity = [value for _, value in IDENTITY]
        cases += 1
    engine = link.engine(0)
    frames = chip.frames
    for words in ([], [0] * 129, [-1], [65536], [True]):
        must_raise(ValueError, lambda: engine.replace_verified(words), 'invalid input accepted')
        cases += 1
    for address in (-1, 128, True, 1.5):
        must_raise(ValueError, lambda: engine.read_instruction(address), 'invalid address accepted')
        cases += 1
    check(chip.frames == frames, 'invalid input performed I/O')
    consumed = [0]
    def endless():
        while True:
            consumed[0] += 1
            yield 0
    must_raise(ValueError, lambda: engine.replace_verified(endless()), 'infinite generator accepted')
    check(consumed[0] == 129 and chip.frames == frames, 'generator not bounded')
    cases += 1
    engine.replace_verified((x for x in (0, 0xaaaa, 0x5555)))
    peer = link.engine(1)
    peer.replace_verified([0x1234, 0xabcd])
    engine.replace_verified([0] * 128)
    check(peer.read_instruction(0) == {'word': 0x1234, 'valid': True}, 'peer memory corrupted')
    check(peer.read_instruction(1) == {'word': 0xabcd, 'valid': True}, 'peer second word corrupted')
    check(chip.starts == 0, 'unexpected automatic START')
    cases += 1
    gc.collect()
    result = dict(status='passed', runtime=sys.implementation.name,
                  cases=cases, frames=chip.frames, commands=chip.commands,
                  starts=chip.starts, heap_free_after_import_gc=imported_free,
                  heap_free_after_workload_gc=free(), lowest_callback_free_sample=chip.min_free)
    print(json.dumps(result))


main()
