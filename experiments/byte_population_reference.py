"""Independent sampled-pin reference for the byte-population experiment.

The echo state machine below describes protocol behavior directly. It does not
decode firmware. ``step_instruction`` is a separate action-bundle interpreter
used to check that the proposed firmware implements those semantics. Neither
model imports, translates, or inspects either hardware implementation.

This is a two-wire echo protocol, not I2C. All receivers share one resolved pad
pair, including their delayed pull-low outputs. Times are sample ticks, not
physical setup/hold guarantees.
"""

from collections import deque
import random


INITIAL_CONTEXT = 12
CONTEXT_BITS = 26


def unpack(context):
    return {
        "saved": (context >> 18) & 255,
        "shift": (context >> 10) & 255,
        "count": (context >> 7) & 7,
        "phase": (context >> 4) & 7,
        "pins": (context >> 2) & 3,
        "drive": context & 3,
    }


def pack(saved=0, shift=0, count=0, phase=0, pins=3, drive=0):
    return ((saved & 255) << 18) | ((shift & 255) << 10) | \
        ((count & 7) << 7) | ((phase & 7) << 4) | \
        ((pins & 3) << 2) | (drive & 3)


def step_echo(context, pins, cfg_xor=0):
    """Direct protocol oracle; branch on wire edges and protocol phase."""
    old = unpack(context)
    new = dict(old, pins=pins)
    old_clock, old_data = old["pins"] >> 1, old["pins"] & 1
    clock, data = pins >> 1, pins & 1
    if old_clock and clock and old_data and not data:
        new.update(phase=1, count=7, drive=0)
    elif old_clock and clock and not old_data and data:
        # Aborting a partial write makes the previously saved byte available
        # on the next falling clock, without committing the partial shift.
        new.update(phase=4 if old["phase"] == 1 else 0, drive=0)
    elif not old_clock and clock:
        if old["phase"] == 1:
            incoming = ((old["shift"] << 1) | data) & 255
            new.update(shift=incoming, count=(old["count"] - 1) & 7)
            if old["count"] == 0:
                new.update(saved=incoming, phase=2)
        elif old["phase"] == 3:
            new["phase"] = 4
        elif old["phase"] == 5:
            new.update(shift=(old["shift"] << 1) & 255,
                       count=(old["count"] - 1) & 7)
            if old["count"] == 0:
                new["phase"] = 6
    elif old_clock and not clock:
        if old["phase"] == 2:
            new.update(phase=3, drive=old["drive"] | 1)
        elif old["phase"] == 4:
            outgoing = old["saved"] ^ cfg_xor
            new.update(phase=5, shift=outgoing, count=7,
                       drive=(old["drive"] & 2) | (1 ^ (outgoing >> 7)))
        elif old["phase"] == 5:
            new["drive"] = (old["drive"] & 2) | (1 ^ (old["shift"] >> 7))
        elif old["phase"] == 6:
            new.update(phase=7, drive=old["drive"] & 2)
    return pack(**new)


def event_kind(old_pins, pins):
    """Instruction-address classification, independently used by interpreter."""
    if old_pins == 3 and pins == 2:
        return 3
    if old_pins == 2 and pins == 3:
        return 4
    if not old_pins & 2 and pins & 2:
        return 1
    if old_pins & 2 and not pins & 2:
        return 2
    return 0


def instruction(phase, alternate=0, branch_zero=0, shift=0, saved=0,
                count=0, drive=0):
    return phase | (alternate << 3) | (branch_zero << 6) | (shift << 7) | \
        (saved << 9) | (count << 11) | (drive << 13)


def echo_program():
    """64 writable action bundles, including defaults for unused event codes."""
    program = [instruction(address >> 3) for address in range(64)]
    for phase in range(8):
        program[(phase << 3) | 3] = instruction(1, count=1, drive=7)
        program[(phase << 3) | 4] = instruction(4 if phase == 1 else 0, drive=7)
    program[1 * 8 + 1] = instruction(1, alternate=2, branch_zero=1,
                                    shift=1, saved=1, count=2)
    program[2 * 8 + 2] = instruction(3, drive=2)
    program[3 * 8 + 1] = instruction(4)
    program[4 * 8 + 2] = instruction(5, shift=2, count=1, drive=4)
    program[5 * 8 + 1] = instruction(5, alternate=6, branch_zero=1,
                                    shift=3, count=2)
    program[5 * 8 + 2] = instruction(5, drive=3)
    program[6 * 8 + 2] = instruction(7, drive=1)
    return program


def step_instruction(context, pins, program, cfg_xor=0):
    """Decode an arbitrary writable action bundle, with all RHS values old."""
    old = unpack(context)
    word = program[8 * old["phase"] + event_kind(old["pins"], pins)]
    new = dict(old, pins=pins)
    new["phase"] = ((word >> 3) & 7) if word & 64 and old["count"] == 0 \
        else word & 7
    incoming = ((old["shift"] << 1) | (pins & 1)) & 255
    shift_action = (word >> 7) & 3
    new["shift"] = (old["shift"], incoming, old["saved"] ^ cfg_xor,
                    (old["shift"] << 1) & 255)[shift_action]
    saved_action = (word >> 9) & 3
    if saved_action == 1 and old["count"] == 0:
        new["saved"] = incoming
    elif saved_action == 2:
        new["saved"] = old["shift"]
    elif saved_action == 3:
        new["saved"] = 0
    new["count"] = (old["count"], 7, (old["count"] - 1) & 7, 0)[(word >> 11) & 3]
    drive_action = (word >> 13) & 7
    if drive_action == 1:
        new["drive"] &= 2
    elif drive_action == 2:
        new["drive"] |= 1
    elif drive_action == 3:
        new["drive"] = (old["drive"] & 2) | (1 ^ (old["shift"] >> 7))
    elif drive_action == 4:
        new["drive"] = (old["drive"] & 2) | (1 ^ ((old["saved"] ^ cfg_xor) >> 7))
    elif drive_action == 5:
        new["drive"] |= 2
    elif drive_action == 6:
        new["drive"] &= 1
    elif drive_action == 7:
        new["drive"] = 0
    return pack(**new)


def simulate(host, n, xor=0, l=2, d=1, tw=16, program=None):
    """Return per-tick records for an unbounded population of independent receivers.

    Each theta in 1..n has two separate inertial filters. Expiry precedes
    ingestion even when a new sample cancels or reverses the expiring value.
    Simultaneous accepted edges invoke the protocol once with both new pins.
    """
    if n < 1 or d < 1 or l < 0 or tw < 1 or not 0 <= xor <= 255:
        raise ValueError("invalid simulation parameters")
    contexts = [INITIAL_CONTEXT] * n
    deadlines = [[None, None] for _ in range(n)]
    pending = [[1, 1] for _ in range(n)]
    pad_delay = deque([3] * d)
    drive_delay = deque([0] * l)
    raw = 3
    records = []
    fault_time = False
    tick = 0
    for host_release in host:
        if host_release not in range(4):
            raise ValueError("host releases must be two-bit integers")
        sample = pad_delay.popleft()
        updates = 0
        sample_changed = raw != sample
        if tick == (1 << tw) - 1:
            fault_time = True
        if fault_time:
            drive = 0
        else:
            for index, context in enumerate(contexts):
                pins = (context >> 2) & 3
                for bit in (0, 1):
                    if deadlines[index][bit] == tick:
                        pins = (pins & ~(1 << bit)) | (pending[index][bit] << bit)
                        deadlines[index][bit] = None
                if pins != (context >> 2) & 3:
                    contexts[index] = step_echo(context, pins, xor) if program is None \
                        else step_instruction(context, pins, program, xor)
                    updates += 1
            command = 0
            for context in contexts:
                command |= context & 3
            if l:
                drive = drive_delay.popleft()
                drive_delay.append(command)
            else:
                drive = command
            changed = raw ^ sample
            if changed:
                for index, context in enumerate(contexts):
                    accepted = (context >> 2) & 3
                    for bit in (0, 1):
                        if changed & (1 << bit):
                            pending[index][bit] = (sample >> bit) & 1
                            deadlines[index][bit] = tick + index + 1 \
                                if (accepted ^ sample) & (1 << bit) else None
            raw = sample
        pad = host_release & (drive ^ 3)
        pad_delay.append(pad)
        regions = 1 + sum(a != b for a, b in zip(contexts, contexts[1:]))
        records.append({"tick": tick, "sample": sample, "raw": raw,
                        "drive": drive, "pad": pad,
                        "contexts": tuple(contexts), "regions": regions,
                        "updates": updates, "sample_changed": sample_changed,
                        "fault_time": fault_time})
        if not fault_time:
            tick += 1
    return records


class EchoHost:
    """Host stimulus generator independent of target acceptance/drive logic."""

    def __init__(self, phase_ticks):
        if phase_ticks < 1:
            raise ValueError("phase_ticks must be positive")
        self.phase_ticks = phase_ticks
        self.host = []
        self.checks = []

    def run(self, release, ticks=None):
        self.host.extend([release] * (self.phase_ticks if ticks is None else ticks))
        return len(self.host) - 1

    def frame(self, value, cfg_xor=0):
        self.run(3)
        self.run(2)
        for bit in range(7, -1, -1):
            data = (value >> bit) & 1
            self.run(data)
            tick = self.run(2 | data)
        self.checks.append({"kind": "saved", "tick": tick, "value": value})
        self.run(1)
        tick = self.run(3)
        self.checks.append({"kind": "ack", "tick": tick, "value": 0})
        self.run(1)
        read_ticks = []
        for _ in range(8):
            read_ticks.append(self.run(3))
            self.run(1)
        self.checks.append({"kind": "reply", "ticks": read_ticks,
                            "value": value ^ cfg_xor})
        self.run(0)
        self.run(2)
        self.run(3)

    def read_saved(self, retained, cfg_xor=0):
        """Read after a partial-write STOP selected the transmit launch phase."""
        self.run(1)
        read_ticks = []
        for _ in range(8):
            read_ticks.append(self.run(3))
            self.run(1)
        self.checks.append({"kind": "reply", "ticks": read_ticks,
                            "value": retained ^ cfg_xor})
        self.run(0)
        self.run(2)
        tick = self.run(3)
        self.checks.append({"kind": "saved", "tick": tick, "value": retained})

    def partial(self, value, bit_count, retained, cfg_xor=0):
        if not 0 <= bit_count < 8:
            raise ValueError("partial frames have fewer than eight bits")
        self.run(3)
        tick = self.run(2)
        self.checks.append({"kind": "saved", "tick": tick, "value": retained})
        for bit in range(7, 7 - bit_count, -1):
            self.run((value >> bit) & 1)
            tick = self.run(2 | ((value >> bit) & 1))
            self.checks.append({"kind": "saved", "tick": tick, "value": retained})
        # Do not introduce another data-clock rise while forming STOP. If the
        # last partial data bit was high, the first transition is a repeated
        # START. START preserves both bytes, and the following STOP launches
        # the saved-byte read mode in either case.
        self.run(2)
        tick = self.run(3)
        self.checks.append({"kind": "saved", "tick": tick, "value": retained})
        self.read_saved(retained, cfg_xor)


def check_echo_records(records, checks):
    """Fail on a wrong retained byte, acknowledgment, or physical reply byte."""
    for check in checks:
        if check["kind"] == "saved":
            values = {context >> 18 for context in records[check["tick"]]["contexts"]}
            assert values == {check["value"]}, (check, values)
        elif check["kind"] == "ack":
            assert records[check["tick"]]["pad"] & 1 == 0, check
        else:
            byte = 0
            for tick in check["ticks"]:
                byte = (byte << 1) | (records[tick]["pad"] & 1)
            assert byte == check["value"], (check, byte)


def fixtures(n, exhaustive=False, l=2, d=1):
    """Yield deterministic fixtures, keeping the default RTL replay modest.

    Capacity fixtures intentionally exceed a small frontier's region bound.
    Their unbounded expected result is valid only before the hardware's explicit
    capacity fault. A capacity fault must release the drive and stay sticky.
    """
    phase = n + d + l + 2

    def fixture(name, xor, host, checks=(), tw=16, capacity=False, program=None):
        expected = simulate(host, n, xor=xor, l=l, d=d, tw=tw, program=program)
        check_echo_records(expected, checks)
        return {"name": name, "xor": xor, "host": host, "expected": expected,
                "program": echo_program() if program is None else program,
                "n": n, "l": l, "d": d,
                "tw": tw, "checks": list(checks), "capacity": capacity}

    values = range(256) if exhaustive else (0, 255, 1, 128, 165, 90, 60, 195)
    for mask in (0, 165):
        host = EchoHost(phase)
        for value in values:
            host.frame(value, mask)
        host.partial(85, 5, 255 if exhaustive else 195, mask)
        # Exhaustive combined streams can exceed a 16-bit time counter.
        yield fixture("clean_xor_%02x" % mask, mask, host.host, host.checks,
                      tw=max(16, len(host.host).bit_length() + 1))

    host = EchoHost(phase)
    host.run(3)
    for width in (1, max(1, n // 2), max(1, n - 1)):
        host.run(2, width)
        host.run(3)
    host.frame(150)
    yield fixture("cancel_and_recover", 0, host.host, host.checks)

    host = EchoHost(phase)
    host.frame(195)
    host.run(3)
    host.run(2)
    host.run(0, max(1, n // 2))
    tick = host.run(2)
    host.checks.append({"kind": "saved", "tick": tick, "value": 195})
    host.run(3)
    host.frame(105)
    yield fixture("partial_diverge_recover", 0, host.host, host.checks)

    host = EchoHost(phase)
    host.frame(165)
    # Insert an extra low-clock pulse into the fourth receive-bit high phase.
    pulse_at = 9 * phase + phase // 2
    width = max(1, n // 2)
    host.host[pulse_at:pulse_at + width] = [host.host[pulse_at] & 1] * width
    host.checks = []  # The corrupted frame is not required to echo correctly.
    # A clock-low/data-low recovery followed by high clock and STOP releases
    # ordinary completed receivers. A fresh full frame restores saved/shift.
    host.run(0)
    host.run(2)
    host.run(3)
    host.frame(105)
    yield fixture("glitch_diverge_recover", 0, host.host, host.checks, capacity=True)

    host = EchoHost(phase)
    host.run(3)
    host.run(2)
    for width in range(1, min(n, 10) + 1):
        host.run(0, width)
        host.run(2)
    yield fixture("capacity_staircase", 0, host.host, capacity=True)

    rng = random.Random(20260920 + n)
    host = []
    for _ in range(48):
        host.extend([rng.randrange(4)] * rng.randrange(1, n + 5))
    host.extend([3] * phase)
    yield fixture("adversarial_seeded", 165, host, capacity=True)

    yield fixture("time_wrap", 0, [3] * 260, tw=8)
    yield fixture("time_wrap_driven", 0, [2] * 260, tw=8,
                  program=[instruction(0, drive=2)] * 64)
