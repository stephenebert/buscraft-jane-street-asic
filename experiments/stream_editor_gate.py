#!/usr/bin/env python3
"""Source-backed falsifier for a proposed sparse editor's state advantage.

Both engines intentionally share the same ordinary edit/counter controller.
Only their CRC update implementations differ. A separate polynomial-division
oracle checks emitted frames, including preservation of pre-existing errors.
No engine receives the CRC seed or final XOR. This is event-domain semantics,
not an RTL implementation, resource mapping, or physical timing experiment.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import itertools
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from experiments.stream_editor_reference import crc

CONFIGURATIONS = ((8, 0x07), (8, 0x1D), (16, 0x1021), (16, 0x8005))


def candidate_update(state, incoming, outgoing, width, poly):
    feedback = (state >> (width-1)) ^ incoming ^ outgoing
    return ((state << 1) & ((1 << width)-1)) ^ (poly if feedback else 0)


def ordinary_update(state, incoming, outgoing, width, poly):
    """Conventional configurable CRC unit, expanded into individual taps."""
    difference_bit = incoming != outgoing
    feedback = bool(state & (1 << (width-1))) != difference_bit
    result = 0
    for bit in range(width):
        shifted = bool(state & (1 << (bit-1))) if bit else False
        toggled = feedback and bool(poly & (1 << bit))
        if shifted != toggled:
            result |= 1 << bit
    return result


def bits(value, width):
    return [(value >> index) & 1 for index in reversed(range(width))]


def integer(values):
    result = 0
    for value in values:
        result = (result << 1) | value
    return result


class Editor:
    """Identical controller/configuration for a fair CRC-representation check.

    Runtime data: CRC register and bit counter only. The simulation objects
    are not gate counts. Configuration stores the polynomial, selected width,
    payload length and four bit-position/action records. No frame data buffer.
    """
    def __init__(self, width, poly, payload_length, edits, update):
        self.width, self.poly = width, poly
        self.payload_length, self.edits, self.update = payload_length, edits, update
        self.delta = self.position = 0

    def state(self):
        return self.delta, self.position

    def accept(self, value, valid=True):
        if not valid:
            return None
        assert value in (0, 1)
        assert self.position < self.payload_length + self.width
        if self.position < self.payload_length:
            mode = self.edits.get(self.position, 3)
            emitted = (0, 1, 1-value, value)[mode]
            self.delta = self.update(self.delta, value, emitted, self.width, self.poly)
        else:
            emitted = value ^ (self.delta >> (self.width-1))
            self.delta = (self.delta << 1) & ((1 << self.width)-1)
        self.position += 1
        assert self.delta < (1 << 16) and self.position < (1 << 10)
        return emitted


def transition_gate():
    checks = 0
    by_configuration = []
    for width, poly in CONFIGURATIONS:
        count = 0
        for state in range(1 << width):
            for incoming, outgoing in itertools.product((0, 1), repeat=2):
                candidate = candidate_update(state, incoming, outgoing, width, poly)
                ordinary = ordinary_update(state, incoming, outgoing, width, poly)
                assert candidate == ordinary, (width, poly, state, incoming, outgoing)
                count += 1
        checks += count
        by_configuration.append(dict(width=width, polynomial=poly, comparisons=count))
    assert checks == 526336
    return dict(comparisons=checks, configurations=by_configuration,
                equal=True, scope='Every delta state and incoming/outgoing bit pair for four chosen polynomial configurations.')


def frame_gate():
    rng = random.Random(0x4316)
    schedules = {'uniform': (2,), 'alternating': (1, 4), 'stalls': (1, 2, 17, 97)}
    counts = Counter()
    action_inputs = set()
    examples = []
    digest = hashlib.sha256()
    for payload_bytes in (1, 8, 64):
        length = payload_bytes*8
        payloads = {'zero': [0]*length, 'alternating': [(i+1) % 2 for i in range(length)],
                    'random': [rng.randrange(2) for _ in range(length)]}
        edits = dict(zip((0, length//3, length//2, length-1), (0, 1, 2, 3)))
        assert len(edits) == 4
        for width, poly in CONFIGURATIONS:
            mask = (1 << width)-1
            for seed in (0, 0xA6D3 & mask):
                for final_xor in (0, mask):
                    for payload_name, produced in payloads.items():
                        original_crc = crc(produced, width, poly, seed, final_xor)
                        for error in ('clean', 'payload_flip', 'crc_flip'):
                            received = produced.copy()
                            received_crc = original_crc
                            if error == 'payload_flip':
                                received[length//4] ^= 1
                            elif error == 'crc_flip':
                                received_crc ^= 1 << (width//2)
                            action_inputs.update((mode, received[position]) for position, mode in edits.items())
                            # Independent edit specification, without invoking
                            # either streaming engine or their CRC recurrence.
                            expected_payload = received.copy()
                            expected_payload[0] = 0
                            expected_payload[length//3] = 1
                            expected_payload[length//2] ^= 1
                            incoming_syndrome = received_crc ^ crc(received, width, poly, seed, final_xor)
                            assert bool(incoming_syndrome) == (error != 'clean')
                            frame = received + bits(received_crc, width)
                            for schedule_name, gaps in schedules.items():
                                candidate = Editor(width, poly, length, edits, candidate_update)
                                ordinary = Editor(width, poly, length, edits, ordinary_update)
                                emitted = []
                                tick = 0
                                for index, value in enumerate(frame):
                                    gap = gaps[index % len(gaps)]
                                    # Check both endpoints of every nonempty
                                    # idle interval. The model has no clocked
                                    # work between accepted events; skipped
                                    # time is not a throughput measurement.
                                    if gap > 1:
                                        before = candidate.state(), ordinary.state()
                                        assert candidate.accept(value, False) is None
                                        assert ordinary.accept(1-value, False) is None
                                        assert (candidate.state(), ordinary.state()) == before
                                        counts['stall_intervals'] += 1
                                    tick += gap
                                    a, b = candidate.accept(value), ordinary.accept(value)
                                    assert a == b and candidate.state() == ordinary.state()
                                    emitted.append(a)
                                    digest.update(f'{counts["frames"]},{tick},{value},{a},{candidate.delta},{candidate.position}\n'.encode())
                                    counts['accepted_bits'] += 1
                                assert emitted[:length] == expected_payload
                                emitted_crc = integer(emitted[length:])
                                expected_crc = crc(expected_payload, width, poly, seed, final_xor)
                                outgoing_syndrome = emitted_crc ^ expected_crc
                                assert outgoing_syndrome == incoming_syndrome
                                # A full fresh CRC is a useful negative control:
                                # it would silently erase the original syndrome.
                                if error != 'clean':
                                    assert emitted_crc != expected_crc
                                    counts['fresh_crc_conceals_original_error'] += 1
                                else:
                                    counts['clean_frames_remain_valid'] += 1
                                assert candidate.state() == (0, length+width)
                                counts['frames'] += 1
                                if (payload_bytes == 8 and width == 16 and poly == 0x1021 and
                                    seed != 0 and final_xor == mask and payload_name == 'random' and
                                    schedule_name == 'stalls'):
                                    examples.append(dict(error=error, received_payload_hex=f'{integer(received):016x}',
                                        emitted_payload_hex=f'{integer(expected_payload):016x}',
                                        received_crc=f'{received_crc:04x}', emitted_crc=f'{emitted_crc:04x}',
                                        fresh_recomputed_crc=f'{expected_crc:04x}',
                                        incoming_syndrome=f'{incoming_syndrome:04x}',
                                        outgoing_syndrome=f'{outgoing_syndrome:04x}', end_tick=tick))
    assert counts['frames'] == 1296 and counts['accepted_bits'] == 267840
    assert counts['clean_frames_remain_valid'] == 432
    assert counts['fresh_crc_conceals_original_error'] == 864
    assert len(examples) == 3
    assert action_inputs == set(itertools.product(range(4), range(2)))
    return dict(counts=counts, trace_sha256=digest.hexdigest(), examples=examples,
                edit_action_input_pairs=sorted(action_inputs),
                equal_emitted_bits_and_states=True, all_syndromes_preserved=True,
                shared_controller=True, independent_oracle='Integer polynomial long division')


def main():
    output = ROOT/'results/stream_editor_gate.json'
    report = dict(schema=1, status='running',
                  scope='Event-domain algebra and logical-state comparison; no synthesized hardware or physical timing.',
                  source_sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in
                    (Path(__file__), ROOT/'experiments/stream_editor_reference.py',
                     ROOT/'docs/archive/plans/stream-editor-experiment-plan.md')})
    try:
        report['transition_gate'] = transition_gate()
        report['frame_gate'] = frame_gate()
        report['logical_storage_comparison'] = dict(
            candidate=dict(crc_register_bits=16, position_register_bits=10,
                           polynomial_bits=16, width_mode_bits=1, length_bits=10,
                           edit_record_bits=44, payload_buffer_bits=0),
            ordinary=dict(crc_register_bits=16, position_register_bits=10,
                          polynomial_bits=16, width_mode_bits=1, length_bits=10,
                          edit_record_bits=44, payload_buffer_bits=0),
            qualification='Logical CRC/counter/configuration state for this fixed contract only; excludes identical I/O, synchronization, loader and framing support. Not area or power.')
        report['decision'] = 'Reject state/representation advantage: conventional difference-fed CRC uses the same state and update. Do not implement as originality lead.'
        report['status'] = 'complete'
        print(f'PASS: {report["transition_gate"]["comparisons"]} state transitions; 1296 frames; 267840 accepted bits.')
        print(report['decision'])
    except Exception as error:
        report['status'], report['error'] = 'failed', str(error)
        raise
    finally:
        output.write_text(json.dumps(report, indent=2)+'\n')


if __name__ == '__main__':
    main()
