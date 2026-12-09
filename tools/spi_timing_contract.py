#!/usr/bin/env python3
"""Bounded timing analysis for downloaded SPI echo programs.

This is an executable digital ISA specification, not RTL or analog timing.
Integer high/low widths and a common continuous phase have two event-order
classes: phase zero, and 0 < phase < one core period. All input changes happen
before a coincident core edge; the peer samples after that edge settles.
"""

from dataclasses import dataclass
from tools.hardware_profile import profile as get_profile

UNITS = 16
CORE_PERIOD_NS = 50


@dataclass(frozen=True)
class TimingCase:
    command: int
    high_clocks: int
    low_clocks: int
    phase_units: int

    def __post_init__(self):
        for name, lo, hi in (("command", 0, 255), ("high_clocks", 1, 4096),
                             ("low_clocks", 1, 4096), ("phase_units", 0, 15)):
            value = getattr(self, name)
            if type(value) is not int or not lo <= value <= hi:
                raise ValueError(f"{name} must be an integer in [{lo}, {hi}]")


class Machine:
    """Supported ISA subset, decoded from the exact executable words.

    Host loading is outside this model. Execution starts with the documented
    register values and two settled input stages. Unsupported or reserved
    encodings fail closed rather than being treated as a no-op.
    """

    MASKS = {0: 0, 1: 15, 2: 4095, 3: 63, 5: 15, 6: 255, 7: 63,
             8: 7, 9: 7, 11: 15, 13: 0, 14: 4095, 15: 15}

    def __init__(self, words, profile="legacy-v1"):
        self.profile = get_profile(profile)
        masks = dict(self.MASKS)
        if self.profile["program_words"] == 128:
            masks.update({3: 127, 7: 127})
            if 12 in masks:
                masks[12] = 1023
        if not 1 <= len(words) <= self.profile["program_words"]:
            raise ValueError("program must occupy 1..%d words" % self.profile["program_words"])
        self.code = []
        for word in words:
            if type(word) is not int or not 0 <= word <= 65535:
                raise ValueError("invalid instruction word")
            op, arg = word >> 12, word & 4095
            if op == 4:
                valid = arg < 256 or arg in (0x100, 0x300)
            else:
                valid = op in masks and not arg & ~masks[op]
            if not valid or (op == 6 and arg == 0):
                raise ValueError(f"unsupported or reserved instruction: {word:04x}")
            self.code.append((op, arg))
        self.pc = self.tx = self.rx = self.count = self.wait = self.watchdog = 0
        self.output, self.direction = 1, 0
        self.running, self.paused, self.fault = True, False, False
        self.meta = self.sync = 10  # CS high, SCLK/MOSI low, MISO pulled high.

    def fail(self):
        self.running, self.paused, self.fault = False, False, True
        self.direction = self.watchdog = self.wait = 0

    def step(self, raw):
        sampled = self.sync
        self.sync, self.meta = self.meta, raw
        if not self.running:
            return
        if self.watchdog == 1:
            self.fail()
            return
        if self.watchdog:
            self.watchdog -= 1
        if self.paused:
            return
        if self.wait:
            self.wait -= 1
            return
        if not 0 <= self.pc < len(self.code):
            self.fail()
            return
        op, arg = self.code[self.pc]
        self.pc += 1
        if op == 0:
            self.running, self.direction, self.watchdog = False, 0, 0
        elif op == 1:
            self.output = arg
        elif op == 2:
            self.wait = arg
        elif op == 3:
            self.pc = arg
        elif op == 4:
            if arg == 0x100:
                self.tx = self.rx
            elif arg == 0x300:
                self.tx = int(f"{self.rx:08b}"[::-1], 2)
            else:
                self.tx = arg
        elif op in (5, 15):
            pin = arg & 3
            value = (self.tx & 1) ^ (arg >> 3) if op == 5 else (arg >> 2) & 1
            direction = bool(arg & (4 if op == 5 else 8))
            field = self.direction if direction else self.output
            field = (field & ~(1 << pin)) | (value << pin)
            if direction:
                self.direction = field
            else:
                self.output = field
            if op == 5:
                self.tx >>= 1
        elif op == 6:
            self.count = arg
        elif op == 7:
            if not self.count:
                self.fail()
            else:
                self.count -= 1
                if self.count:
                    self.pc = arg
        elif op == 8:
            if (sampled >> (arg & 3)) & 1 != (arg >> 2):
                self.pc -= 1
        elif op == 9:
            value = (sampled >> (arg & 3)) & 1
            self.rx = (self.rx >> 1) | (value << 7) if arg & 4 else ((self.rx << 1) | value) & 255
        elif op == 11:
            self.direction = arg
        elif op == 13:
            self.paused = True
        elif op == 14:
            self.watchdog = arg * 256


def run_case(words, case, machine_type=Machine, writable_mask=15):
    """Return externally checkable observations, plus a compact transition trace."""
    changes, samples = {}, {}
    start = 32 * UNITS + case.phase_units
    tick = start + 8 * UNITS
    changes[start] = case.command >> 7
    for bit in range(16):
        data = (case.command >> (7 - bit)) & 1 if bit < 8 else 1 - (case.command & 1)
        changes[tick] = 4 | data
        if bit >= 8:
            samples[tick] = bit - 8
        fall = tick + case.high_clocks * UNITS
        next_data = (case.command >> (6 - bit)) & 1 if bit < 7 else 1 - (case.command & 1)
        changes[fall] = next_data
        tick = fall + case.low_clocks * UNITS
    changes[tick] = 8
    end = tick + 32 * UNITS
    core = machine_type(words)
    raw = 8
    last_change, previous = 0, (1, False)
    trace, observations = [], []
    ownership = True
    for time in sorted(set(range(0, end + 1, UNITS)) | changes.keys() | samples.keys()):
        if time in changes:
            raw = changes[time]
        if time % UNITS == 0:
            # Resolve the four external pads before the core samples stage one.
            resolved = raw | 2
            resolved &= ~(core.direction & writable_mask & ~core.output)
            core.step(resolved)
        direction = core.direction & writable_mask
        enabled = bool(direction & 2)
        value = (core.output >> 1) & 1 if enabled else 1
        current = value, enabled
        if current != previous:
            trace.append(dict(time_units=time, value=value, enabled=enabled))
            last_change = time
        previous = current
        ownership &= not bool(direction & ~2) and not (enabled and bool(raw & 8))
        if time in samples:
            observations.append(dict(time=time, value=value, enabled=enabled,
                                     setup=time - last_change))
    holds, hold_censored = [], []
    for sample in observations:
        following = next((row["time_units"] for row in trace
                          if row["time_units"] > sample["time"]), None)
        holds.append((end if following is None else following) - sample["time"])
        hold_censored.append(following is None)
    response = 0
    for sample in observations:
        response = response * 2 + sample["value"]
    return dict(response=response, command_readback=core.rx if not core.running or core.paused else None,
                setup_units=[s["setup"] for s in observations], hold_units=holds,
                response_sample_units=[s["time"] for s in observations],
                response_enabled=[s["enabled"] for s in observations], ownership_ok=ownership,
                fault=core.fault, paused=core.paused, released=(core.direction & writable_mask) == 0,
                miso_transitions=trace, hold_censored=hold_censored)


def requirements(result, command, setup_units=16, hold_units=16):
    return dict(response=result["response"] == command,
                capture=result["command_readback"] == command,
                drive=all(result["response_enabled"]) and result["ownership_ok"] and result["released"],
                completion=result["paused"] and not result["fault"],
                setup=min(result["setup_units"]) >= setup_units,
                hold=min(result["hold_units"]) >= hold_units)


def phase_bounds(result, phase):
    """Infima in the selected phase class, in units of 1/16 core period.

    For 0<phi<T, state and output transition core edges are identical. Sample
    times move with phi: setup has slope+1 and hold slope-1. A censored hold
    ends at CSrelease+32T, which moves with phi and so has slope0. Checking
    these endpoints is exact for the declared digital waveform family. It
    does not cover jitter, independent pin skew or variable synchronizer delay.
    """
    if phase == 0:
        return min(result["setup_units"]), min(result["hold_units"])
    return (min(value - phase for value in result["setup_units"]),
            min(value if censored else value - (UNITS - phase)
                for value, censored in zip(result["hold_units"], result["hold_censored"])))


def analyze_width(words, high, low, profile="legacy-v1"):
    """Exhaust all bytes and both phase classes for this fixed width pair."""
    failed = dict.fromkeys(("response", "capture", "drive", "completion", "setup", "hold"), 0)
    minimum_setup = minimum_hold = 10**9
    witness = None
    for command in range(256):
        for phase in (0, 8):
            case = TimingCase(command, high, low, phase)
            result = run_case(words, case, machine_type=lambda program: Machine(program, profile))
            verdict = requirements(result, command)
            setup, hold = phase_bounds(result, phase)
            minimum_setup, minimum_hold = min(minimum_setup, setup), min(minimum_hold, hold)
            verdict["setup"], verdict["hold"] = setup >= UNITS, hold >= UNITS
            for requirement, passed in verdict.items():
                failed[requirement] += not passed
            # Prefer an observed timing failure with otherwise correct behavior.
            observed = requirements(result, command)
            if witness is None and all(observed[k] for k in ("response", "capture", "drive", "completion")) and not all(observed.values()):
                witness = dict(command=command, high_clocks=high, low_clocks=low, phase_units=phase)
    return dict(high_clocks=high, low_clocks=low, byte_phase_classes=512,
                passed=not any(failed.values()), failed_classes_by_requirement=failed,
                setup_infimum_units=minimum_setup, hold_infimum_units=minimum_hold,
                witness=witness)
