"""Executable SPI proposal, not RTL: python3 experiments/spi_response_baseline.py.

Time units are 1/16 core period. External changes precede coincident core edges;
SPI observations follow them. Every instruction consumes OLD synchronizer stage
2, then stage2 <- stage1 and stage1 <- raw. Metastability is not modeled.
"""

import json
import math

T = 16
SCLK, MOSI, CS, MISO = 0, 1, 2, 1


def word(op, operand=0):
    return (op << 12) | operand


# Proposed opcodes 8: WAITPIN {level, pin[2:0]}, 9: INBIT pin[2:0],
# 10: JBIT {register_bit[2:0], target[5:0]}. Unused operand bits are zero.
PROGRAM = [
    word(8, 8 | CS), word(8, CS), word(4), word(6, 8),
    word(8, SCLK), word(8, 8 | SCLK), word(9, MOSI), word(7, 4),
    word(10, 12), word(8, SCLK), word(1, 1), word(3, 14),
    word(8, SCLK), word(1, 3), word(8, 8 | CS), word(3, 0),
]
assert len(PROGRAM) <= 64


class Core:
    """ISA semantics with a preloaded program; loader/reset handshakes omitted."""

    def __init__(self, program=PROGRAM):
        self.program = program
        self.pc = self.shift = self.count = self.wait = 0
        self.output = 1
        self.sync1 = self.sync2 = 1 << CS
        self.stopped = self.fault = False

    def step(self, raw):
        sampled = self.sync2
        self.sync2, self.sync1 = self.sync1, raw
        if self.stopped:
            return "stopped"
        if self.wait:
            self.wait -= 1
            return "wait"
        try:
            if not 0 <= self.pc < min(64, len(self.program)):
                raise ValueError("invalid fetch")
            instruction = self.program[self.pc]
            op, arg = instruction >> 12, instruction & 0xfff
            masks = (0, 255, 4095, 63, 255, 7, 255, 63, 15, 7, 511)
            if op >= len(masks) or arg & ~masks[op]:
                raise ValueError("reserved encoding")
            next_pc = self.pc + 1
            action = ("HALT", "OUT", "WAIT", "JMP", "LOAD", "SHIFT",
                      "COUNT", "LOOP", "WAITPIN", "INBIT", "JBIT")[op]
            if op == 0:
                self.stopped = True
            elif op == 1:
                self.output = arg
            elif op == 2:
                self.wait = arg
            elif op == 3:
                next_pc = arg
            elif op == 4:
                self.shift = arg
            elif op == 5:
                self.output = ((self.output & ~(1 << arg)) |
                               ((self.shift & 1) << arg))
                self.shift >>= 1
            elif op == 6:
                if arg == 0:
                    raise ValueError("zero COUNT")
                self.count = arg
            elif op == 7:
                if self.count == 0:
                    raise ValueError("zero LOOP")
                self.count -= 1
                if self.count:
                    next_pc = arg
            elif op == 8:
                if ((sampled >> (arg & 7)) & 1) != (arg >> 3):
                    next_pc = self.pc
                    action = "WAITPIN blocked"
            elif op == 9:
                self.shift = ((self.shift << 1) | ((sampled >> arg) & 1)) & 255
            elif op == 10 and self.shift & (1 << (arg >> 6)):
                next_pc = arg & 63
            self.pc = next_pc
            return action
        except ValueError as error:
            self.stopped = self.fault = True
            self.output = 1
            return str(error)


def waveform(commands, high, low, phase, stall=None):
    """Mode 0; widths in core clocks. stall=(bit_index, 'high'/'low', clocks)."""
    changes, rises, frames = {}, {}, []
    start = 32 * T + phase
    for command in commands:
        changes[start] = ((command >> 7) & 1) << MOSI
        tick = start + 8 * T  # CS setup time, including receiver initialization.
        frame = dict(command=command, start=start, rises=[], inputs=[],
                     decoded=[], commits=[], observations=[])
        frames.append(frame)
        for bit in range(16):
            data = ((command >> (7 - bit)) & 1) if bit < 8 else 1 - (command & 1)
            changes[tick] = (data << MOSI) | (1 << SCLK)
            rises[tick] = (len(frames) - 1, bit)
            frame["rises"].append(tick)
            extra_h = stall[2] if stall and stall[:2] == (bit, "high") else 0
            extra_l = stall[2] if stall and stall[:2] == (bit, "low") else 0
            fall = tick + (high + extra_h) * T
            next_data = ((command >> (6 - bit)) & 1) if bit < 7 else 1 - (command & 1)
            changes[fall] = next_data << MOSI
            tick = fall + (low + extra_l) * T
        changes[tick] = 1 << CS
        frame["end"] = tick
        start = tick + 16 * T
    return changes, rises, frames, start


def run(commands, high, low, phase, stall=None, trace=False, program=PROGRAM):
    """Check this command/reply workload, with model-exposed receive diagnostics.

    Each program must decode once at JBIT or immediately before its reply SHIFT,
    and commit once with OUT or SHIFT, no earlier than the command's final fall.
    That chosen response window is an additional check, not implied by correct
    response samples or their setup margin. Failures retain separate reasons.
    """
    changes, rises, frames, end = waveform(commands, high, low, phase, stall)
    core, raw, frame_index = Core(program), 1 << CS, 0
    last_change, timeline, failures = -100 * T, [], []
    for tick in sorted(set(range(0, end + 1, T)) | changes.keys() | rises.keys()):
        event = []
        if tick in changes:
            raw = changes[tick]
            event.append("raw=" + format(raw, "03b"))
        while frame_index + 1 < len(frames) and tick >= frames[frame_index + 1]["start"]:
            frame_index += 1
        frame = frames[frame_index]
        if tick % T == 0:
            old_output, old_pc, old_shift = core.output, core.pc, core.shift
            sampled = core.sync2
            action = core.step(raw)
            if (old_output ^ core.output) & (1 << MISO):
                last_change = tick
            if action == "INBIT":
                frame["inputs"].append((tick, (sampled >> MOSI) & 1))
            elif action == "JBIT":
                frame["decoded"].append((tick, core.shift))
            elif action == "SHIFT":
                frame["decoded"].append((tick, old_shift))
                frame["commits"].append(tick)
            elif action == "OUT":
                frame["commits"].append(tick)
            event.append("pc=%d %s sample=%03d shift=%02x MISO=%d" %
                         (old_pc, action, int(format(sampled, "03b")),
                          core.shift, (core.output >> MISO) & 1))
        if tick in rises:
            index, bit = rises[tick]
            frame = frames[index]
            value = (core.output >> MISO) & 1
            frame["observations"].append(value)
            event.append("SPI rise %d MISO=%d" % (bit + 1, value))
            if bit >= 8 and value != (frame["command"] & 1):
                failures.append((tick, "wrong response bit", index, bit + 1))
            if bit == 8:
                frame["setup_clocks"] = (tick - last_change) / T
                if tick - last_change < T:
                    failures.append((tick, "first response setup below one core period", index, 9))
        if trace:
            timeline.append((tick / T, "; ".join(event)))
    for index, frame in enumerate(frames):
        fall = frame["rises"][7] + high * T
        if stall and stall[:2] == (7, "high"):
            fall += stall[2] * T
        if any(tick < fall for tick in frame["commits"]):
            failures.append((fall, "response before command falling edge", index, None))
        expected = [(frame["command"] >> (7 - bit)) & 1 for bit in range(8)]
        if [bit for _, bit in frame["inputs"]] != expected:
            failures.append((frame["end"], "captured command bits differ", index, None))
        if len(frame["decoded"]) != 1 or frame["decoded"][0][1] != frame["command"]:
            failures.append((frame["end"], "decoded command differs", index, None))
        if len(frame["commits"]) != 1 or core.fault:
            failures.append((frame["end"], "missing/extra response or execution fault", index, None))
    failures.sort()
    latencies = [(f["commits"][0] - f["rises"][7]) / T
                 for f in frames if len(f["commits"]) == 1]
    result = dict(passed=not failures, failures=failures,
                  response_commit_latency_clocks=max(latencies, default=None),
                  minimum_first_response_setup_clocks=min(f["setup_clocks"] for f in frames))
    if trace:
        result["frames"] = frames
        if failures:
            when = failures[0][0] / T
            result["first_failure_timeline"] = [row for row in timeline
                                                if when - 12 <= row[0] <= when + 2]
    return result


def study():
    # Check the final-bit branch first, including transition from the opposite reply.
    assert run((0, 1, 0), 10, 10, 1)["passed"]
    report = dict(core_hz=20000000, program_words=len(PROGRAM), phase_units=T,
                  phases=list(range(0, T, 2)), matrices=[], boundary=[], stalls=[])
    first_failure = None
    for half in (10, 5):
        maximum, failed, minimum_setup = 0, 0, float("inf")
        phase_failed, latency_bound, setup_bound = 0, 0, float("inf")
        for command in range(256):
            for phase in report["phases"]:
                result = run((command ^ 1, command), half, half, phase)
                failed += not result["passed"]
                maximum = max(maximum, result["response_commit_latency_clocks"] or 0)
                minimum_setup = min(minimum_setup, result["minimum_first_response_setup_clocks"])
                if phase in (0, T // 2):
                    # Integer external intervals preserve event order throughout
                    # 0 < phase < T. Setup is k+phase/T; latency is j-phase/T.
                    # See the restricted analytical argument in the experiment doc.
                    phase_failed += not result["passed"]
                    latency = result["response_commit_latency_clocks"] or 0
                    setup = result["minimum_first_response_setup_clocks"]
                    latency_bound = max(latency_bound, math.ceil(latency))
                    setup_bound = min(setup_bound, math.floor(setup))
        report["matrices"].append(dict(spi_hz=20000000 // (2 * half),
                                       pairs=2048, failed_pairs=failed,
                                       worst_commit_latency_clocks=maximum,
                                       minimum_first_response_setup_clocks=minimum_setup,
                                       continuous_phase=dict(
                                           representative_pairs=512,
                                           failed_representative_pairs=phase_failed,
                                           commit_latency_supremum_clocks=(
                                               latency_bound if not phase_failed else None),
                                           first_response_setup_infimum_clocks=(
                                               setup_bound if not phase_failed else None))))
    for high in range(2, 9):
        for low in range(2, 9):
            failed, maximum = 0, 0
            for command in (0x00, 0x55, 0xaa, 0xfe):
                for phase in report["phases"]:
                    result = run((command ^ 1, command), high, low, phase)
                    failed += not result["passed"]
                    maximum = max(maximum, result["response_commit_latency_clocks"] or 0)
                    if not result["passed"] and first_failure is None:
                        first_failure = dict(high=high, low=low, command=command,
                                             phase=phase, result=run((command ^ 1, command),
                                             high, low, phase, trace=True))
            report["boundary"].append(dict(high=high, low=low, failed_pairs=failed,
                                           pairs=32, worst_commit_latency_clocks=maximum))
    for bit in (0, 3, 7, 8, 15):
        for level in ("high", "low"):
            results = [run((0xaa, 0xab), 5, 5, phase, (bit, level, 37))
                       for phase in report["phases"]]
            failed = sum(not result["passed"] for result in results)
            report["stalls"].append(dict(bit=bit, level=level, clocks=37,
                                         pairs=8, failed_pairs=failed,
                                         worst_commit_latency_clocks=max(
                                             r["response_commit_latency_clocks"] for r in results)))
    report["first_boundary_failure"] = first_failure
    report["near_boundary_setup_failure"] = dict(high=5, low=4, command=0, phase=2,
                                                 result=run((1, 0), 5, 4, 2, trace=True))
    return report


if __name__ == "__main__":
    print(json.dumps(study(), indent=2))
