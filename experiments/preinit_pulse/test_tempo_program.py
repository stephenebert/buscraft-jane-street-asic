# SPDX-License-Identifier: Apache-2.0
"""Engineering instruction-model checks, not RTL or Linux measurements."""
import bisect
import os
from pathlib import Path
import unittest

from experiments.preinit_pulse.tempo_program import firmware
from experiments.preinit_pulse.tempo_program_v1 import firmware as first_candidate
from experiments.short_pulse_comparison import tempo_program as prior
from experiments.robust_trigger.stimulus import generate
from experiments.linux_integration.peer import Controller, Mcp23017
from experiments.short_pulse_comparison.audit import decode_i2c, find_anchors


def model(words, stimulus, start_phase_ps=0):
    """Subset interpreter with a fixed40ns input delay; no RTL/internal state."""
    ticks = 40000
    end = stimulus["duration_ps"] + 2_000_000_000
    events = stimulus["events"]
    times = [event[0] for event in events]
    pc = x = y = shift = output = direction = time = 0
    time = start_phase_ps
    edges, last = [], 0
    while time <= end:
        external = events[max(0, bisect.bisect_right(times, time - ticks)-1)][1]
        pins = ((external & 1) << 6) | (((external >> 1) & 1) << 4) | 128
        word = words[pc]
        op, arg, operand, delay = word >> 20, (word >> 16) & 15, (word >> 8) & 255, word & 255
        next_pc = (pc+1) % 64
        stalled = False
        if op == 0:
            pass
        elif op == 1:
            if arg == 0: output = operand
            elif arg == 1: direction = operand
            elif arg == 2: x = operand
            elif arg == 3: y = operand
            elif arg == 4: shift = operand
            elif arg == 5: output |= operand
            elif arg == 6: output &= ~operand & 255
            else: raise AssertionError("unsupported SET")
        elif op == 3:
            bit = (pins >> (arg & 7)) & 1
            if operand & 1:
                shift = (shift & 254) | bit if arg & 8 else (shift & 127) | (bit << 7)
            elif arg & 8:
                shift = ((shift << 1) | bit) & 255
            else:
                shift = (shift >> 1) | (bit << 7)
        elif op == 4:
            take = False
            if arg == 0: take = True
            elif arg == 1:
                take = x != 0
                if take: x -= 1
            elif arg == 2:
                take = y != 0
                if take: y -= 1
            elif arg == 3: take = shift == 0
            elif arg == 4: take = shift != 0
            elif arg == 6: take = y == 0
            else: raise AssertionError("unsupported JMP")
            if take: next_pc = operand
        elif op == 5:
            stalled = ((pins >> (arg & 7)) & 1) != ((arg >> 3) & 1)
        elif op == 8:
            if arg == 1: shift = y
            elif arg == 4: shift ^= operand
            elif arg == 5: shift &= operand
            else: raise AssertionError("unsupported ALU")
        else:
            raise AssertionError("unsupported opcode")
        event = (output & direction) >> 1 & 1
        if event != last:
            edges.append((time, event))
            last = event
        if stalled:
            time += ticks
        else:
            pc = next_pc
            time += ticks * (delay+1)
    return edges


def startup_stimulus(target_present):
    """Pure unchanged controller/peer model, including SDA release after ACK.

    The older Bus helper did not expose this low-clock release before STOP.
    These are the eleven actual Linux configuration payloads, followed by two
    ordinary INTF reads. The check must qualify the first read, not the second.
    """
    peer = Mcp23017()
    payloads = ([10, 8, 8], [0, 127, 255], [0, 127, 127], [0, 127, 127],
                [2, 0, 0], [4, 1, 0], [6, 0, 0], [8, 0, 0],
                [10, 8, 8], [12, 0, 0], [20, 0, 0])
    transfers = [[dict(addr=32, flags=0, data=payload)] for payload in payloads]
    if target_present:
        transfers += [[dict(addr=32, flags=0, data=[14]), dict(addr=32, flags=1, len=2)]]*2
    sda = scl = 1
    time, events = 20_000_000, [[0, 11]]
    for messages in transfers:
        controller = Controller(messages, half_period_clocks=100)
        while not controller.done:
            controller.step(sda, scl)
            scl = (controller.drive >> 1) & 1
            sda = (controller.drive & 1) & int(not peer.sda_low)
            peer.bus(sda, scl, time)
            sda = (controller.drive & 1) & int(not peer.sda_low)
            peer.settled(sda, scl)
            pins = sda | (scl << 1) | 8
            if pins != events[-1][1]:
                events.append([time, pins])
            time += 50_000
        time += 70_000_000
    return dict(events=events, duration_ps=time+100_000_000)


def anchors(stimulus):
    rows = [dict(t_ps=t, sda=value & 1, scl=(value >> 1) & 1)
            for t, value in stimulus['events']]
    rows.append(dict(rows[-1], t_ps=stimulus['duration_ps']))
    return find_anchors(decode_i2c(rows))


class TempoPreinitProgramTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path(os.environ.get("TEMPO_SOURCE_ROOT", str(prior.DEFAULT_SOURCE)))
        cls.program = firmware(10, 1800, cls.source)

    def test_native_capacity_and_unchanged_uart(self):
        baseline = prior.firmware(10, 1800, self.source)
        self.assertEqual(self.program["engines"][0], baseline["engines"][0])
        self.assertEqual([engine["word_count"] for engine in self.program["engines"]], [53, 64])
        self.assertEqual(firmware(10, 2000, self.source)["engines"][1]["word_count"], 64)
        # A second long-delay loop exceeds this repaired candidate's capacity.
        # The fixed 10us/1800us task is supported; do not imply all pairs fit.
        with self.assertRaisesRegex(ValueError, 'engine capacity is 64'):
            firmware(2000, 2000, self.source)

    def test_full_startup_first_anchor_and_clock_phases(self):
        for present in (False, True):
            stimulus = startup_stimulus(present)
            target = anchors(stimulus)
            self.assertEqual(len(target), 2 if present else 0)
            for phase in (0, 10_000, 20_000, 30_000):
                with self.subTest(target=present, phase=phase):
                    edges = model(self.program['engines'][1]['words'], stimulus, phase)
                    self.assertEqual([value for _, value in edges], [1, 0] if present else [])
                    if present:
                        self.assertTrue(target[0]+10_000_000 <= edges[0][0] <= target[0]+12_000_000)
                        self.assertEqual(edges[1][0]-edges[0][0], 1_800_000_000)

    def test_regression_exposes_v1_false_start(self):
        stimulus = startup_stimulus(True)
        baseline = first_candidate(10, 1800, self.source)
        edges = model(baseline['engines'][1]['words'], stimulus)
        self.assertEqual([value for _, value in edges], [1, 0])
        self.assertGreater(edges[0][0], anchors(stimulus)[0]+12_000_000)

    def test_declared_prefix_instruction_semantics(self):
        recipe = dict(address=32, pointer=14)
        prefixes = ("none", "other_address", "other_register", "address_nack",
                    "pointer_nack", "partial_stop", "restart_other_address")
        for prefix in prefixes:
            for present in (False, True):
                for half in (1300000, 5000000):
                    for phase in (0, 25000):
                        with self.subTest(prefix=prefix, target=present, half=half, phase=phase):
                            stimulus = generate(dict(prefix=prefix, target_present=present,
                                half_period_ps=half, phase_ps=phase), recipe)
                            edges = model(self.program["engines"][1]["words"], stimulus)
                            self.assertEqual([level for _,level in edges], [1,0] if present else [])
                            if present:
                                self.assertEqual(edges[1][0]-edges[0][0], 1_800_000_000)

    def test_none_mode_keeps_output_low(self):
        candidate = firmware(10, 1800, self.source, output_mode="none")
        self.assertEqual(candidate["engines"][0], self.program["engines"][0])
        stimulus = generate(dict(prefix="partial_stop", target_present=True,
            half_period_ps=5000000, phase_ps=0), dict(address=32,pointer=14))
        self.assertEqual(model(candidate["engines"][1]["words"], stimulus), [])


if __name__ == "__main__":
    unittest.main()
