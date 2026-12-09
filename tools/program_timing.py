"""Shared instruction semantics and UART phase analysis for timing contracts."""

from dataclasses import dataclass
from itertools import islice
from tools.spi_timing_contract import Machine

PERIOD_PS = 50000
UNIT_PS = 3125


def checked_commands(commands):
    """Require a nonempty, bounded byte domain for a timing result."""
    try:
        values = list(islice(commands, 257))
    except TypeError as error:
        raise ValueError("commands must be an iterable of bytes") from error
    if not 1 <= len(values) <= 256:
        raise ValueError("commands must contain 1..256 bytes")
    if any(type(value) is not int or not 0 <= value <= 255 for value in values):
        raise ValueError("commands must contain integer bytes")
    return values


class ProgramMachine(Machine):
    """Extend the checked SPI interpreter with RX comparisons, pin jumps and TRAP.

    The parent supplies execution priorities and all remaining opcodes. These
    extra control-flow operations consume the same old synchronized input and
    RX state as the written ISA. They add no extra instruction cycles.
    """
    MASKS = {**Machine.MASKS, 0: 4095, 10: 255, 12: 511}

    def __init__(self, words, initial_inputs=15, profile="legacy-v1"):
        super().__init__(words, profile)
        if type(initial_inputs) is not int or not 0 <= initial_inputs <= 15:
            raise ValueError("initial inputs must be a four-bit integer")
        self.meta = self.sync = initial_inputs

    def step(self, raw):
        execute = (self.running and self.watchdog != 1 and not self.paused and
                   not self.wait and 0 <= self.pc < len(self.code))
        op, arg = self.code[self.pc] if execute else (None, None)
        sampled, received = self.sync, self.rx
        super().step(raw)
        if op == 0 and arg:
            self.fail()
        elif op == 10 and received != arg:
            self.pc += 1
        elif op == 12 and ((sampled >> ((arg >> 6) & 3)) & 1) == ((arg >> 8) & 1):
            self.pc = (arg & 63) | ((arg & 512) >> 3)


@dataclass(frozen=True)
class UartCase:
    command: int
    bit_period_units: int
    start_phase_ps: int
    end_guard_clocks: int = 64

    def __post_init__(self):
        for name, low, high in (("command", 0, 255), ("bit_period_units", 16, 65536),
                                ("start_phase_ps", 0, PERIOD_PS - 1),
                                ("end_guard_clocks", 0, 1024)):
            value = getattr(self, name)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"{name} must be an integer from {low} through {high}")


def uart_phase_cells(bit_period_units):
    """Exact event-order partition for one 8N1 frame with a common start phase.

    Every external boundary is 32T+phi+j*B. End-of-observation is j=10 plus
    an integer guard. Isolate each coincidence with a core rising edge and
    one interior representative between adjacent coincidences. Integer B in
    3125ps units guarantees each open cell contains an integer-picosecond point.
    Boundary inclusion deliberately assumes ideal external-before-core order.
    """
    UartCase(0, bit_period_units, 0)
    boundaries = sorted({(-j * bit_period_units * UNIT_PS) % PERIOD_PS for j in range(11)})
    cells = []
    for index, left in enumerate(boundaries):
        right = boundaries[index + 1] if index + 1 < len(boundaries) else PERIOD_PS
        cells.append(dict(kind="point", left_ps=left, right_ps=left, representative_ps=left))
        cells.append(dict(kind="open", left_ps=left, right_ps=right,
                          representative_ps=(left + right) // 2))
    return cells


def run_uart_case(words, case, accelerated=True, profile="legacy-v1", writable_mask=15):
    start = 32 * PERIOD_PS + case.start_phase_ps
    bit_period = case.bit_period_units * UNIT_PS
    end = start + 10 * bit_period + case.end_guard_clocks * PERIOD_PS
    bits = [0] + [(case.command >> bit) & 1 for bit in range(8)] + [1]
    changes = {start + index * bit_period: value for index, value in enumerate(bits)}
    core, raw, ownership = ProgramMachine(words, profile=profile), 15, True
    if not accelerated:
        # Deliberately simple reference path for differential validation.
        for tick in sorted(set(range(0, end + 1, PERIOD_PS)) | changes.keys()):
            if tick in changes:
                raw = 14 | changes[tick]
            if tick % PERIOD_PS == 0:
                core.step(raw & ~(core.direction & writable_mask & ~core.output))
            ownership &= (core.direction & writable_mask) == 0
    else:
        events, index, tick = sorted(changes.items()), 0, 0
        while tick <= end:
            while index < len(events) and events[index][0] <= tick:
                raw = 14 | events[index][1]
                index += 1
            resolved = raw & ~(core.direction & writable_mask & ~core.output)
            ownership &= (core.direction & writable_mask) == 0
            skip = 0
            if core.meta == core.sync == resolved:
                next_change = events[index][0] if index < len(events) else end + PERIOD_PS
                available = min((end - tick) // PERIOD_PS + 1,
                                (next_change - tick + PERIOD_PS - 1) // PERIOD_PS)
                if core.running and core.watchdog:
                    available = min(available, core.watchdog - 1)
                if not core.running or core.paused:
                    skip = available
                elif core.wait:
                    skip = min(available, core.wait)
                elif 0 <= core.pc < len(core.code):
                    op, arg = core.code[core.pc]
                    if op == 8 and ((resolved >> (arg & 3)) & 1) != arg >> 2:
                        skip = available
            if skip:
                # Only clocks that cannot change pins, RX, PC or synchronized
                # input are skipped. Never cross an external edge, wait end or
                # watchdog-expiry edge. There are no host actions in this frame.
                if core.running:
                    if core.watchdog:
                        core.watchdog -= skip
                    if not core.paused and core.wait:
                        core.wait -= skip
                tick += skip * PERIOD_PS
            else:
                core.step(resolved)
                ownership &= (core.direction & writable_mask) == 0
                tick += PERIOD_PS
    return dict(readback=core.rx if core.paused or not core.running else None,
                paused=core.paused, fault=core.fault, released=(core.direction & writable_mask) == 0,
                ownership_ok=ownership)


def uart_requirements(result, command):
    return dict(data=result["readback"] == command,
                completion=result["paused"] and not result["fault"],
                ownership=result["ownership_ok"] and result["released"])


def analyze_uart_period(words, period, commands=range(256), end_guard_clocks=64, profile="legacy-v1", writable_mask=15):
    commands = checked_commands(commands)
    cells = uart_phase_cells(period)
    failures = dict.fromkeys(("data", "completion", "ownership"), 0)
    first_failure = None
    count = 0
    for command in commands:
        for cell in cells:
            case = UartCase(command, period, cell["representative_ps"], end_guard_clocks)
            result = run_uart_case(words, case, profile=profile, writable_mask=writable_mask)
            verdict = uart_requirements(result, command)
            count += 1
            for name, passed in verdict.items():
                failures[name] += not passed
            if first_failure is None and not all(verdict.values()):
                first_failure = dict(command=command, bit_period_units=period,
                                     start_phase_ps=case.start_phase_ps, end_guard_clocks=end_guard_clocks,
                                     violated=[name for name, passed in verdict.items() if not passed],
                                     expected=result)
    return dict(bit_period_units=period, bit_period_clocks=period / 16,
                phase_cells=len(cells), cases=count, passed=not any(failures.values()),
                failed_cases_by_requirement=failures, counterexample=first_failure)
