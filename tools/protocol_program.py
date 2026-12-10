#!/usr/bin/env python3
"""Small downloadable programs for the ISA in docs/programmable-io.md.

These generators supply protocol framing, not protocol-specific hardware.
Programs stop at PAUSE for host readback, then HALT on an ordinary RESUME.
Pins: I2C SDA/SCL=0/1; SPI MOSI/MISO/SCLK/CS=0/1/2/3;
the breakpoint additionally uses SWDIO/SWCLK=2/3.
Watchdog units are 256 core clocks; the default budget is 65,536 clocks.
SPI-master and I2C generators reject budgets too short for their no-stall
transfer plus 256 host-readback clocks. Bus waits, stretching and longer host
pauses require additional explicitly chosen budget; expiry still faults.
"""

from dataclasses import dataclass
from itertools import islice
from typing import Dict, List
try:
    from tools.hardware_profile import QUAD, WIDE, profile as get_profile
except ModuleNotFoundError:  # Imported by a directly executed tool script.
    from hardware_profile import QUAD, WIDE, profile as get_profile

BASE_INSTRUCTION_SET = "base-v1"
BYTE_INSTRUCTION_SET = "byte-ops-v1"
EDGE_INSTRUCTION_SET = "edge-shift-v1"
SHARED_INSTRUCTION_SET = "shared-sram-v1"
WORD_INSTRUCTION_SET = "word16-v1"
# Each hardware ISA includes all instructions from the preceding one.
INSTRUCTION_SETS = (BASE_INSTRUCTION_SET, BYTE_INSTRUCTION_SET, EDGE_INSTRUCTION_SET, SHARED_INSTRUCTION_SET, WORD_INSTRUCTION_SET)


def _isa_level(name):
    if type(name) is not str or name not in INSTRUCTION_SETS:
        raise ValueError("unknown instruction set: " + str(name))
    return INSTRUCTION_SETS.index(name)


def supports_instruction_set(target, required):
    """Return whether a known target ISA implements a program's selected ISA."""
    return _isa_level(target) >= _isa_level(required)


def validate_instruction_set(name=BASE_INSTRUCTION_SET, profile="legacy-v1"):
    """Check the requested ISA against the selected routing profile."""
    capabilities = get_profile(profile)
    level = _isa_level(name)
    if name == WORD_INSTRUCTION_SET and profile != WIDE:
        raise ValueError(f"{name} requires the {WIDE} hardware profile")
    if name == SHARED_INSTRUCTION_SET and profile not in (QUAD, WIDE):
        raise ValueError(f"{name} requires the {QUAD} hardware profile or {WIDE}")
    if level > 0 and not capabilities["configurable_pins"]:
        raise ValueError(f"{name} requires the flex-v3 hardware profile, flex-sram-512, {QUAD} or {WIDE}")
    return name


def _integer(value, low, high, name):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError("{} must be an integer from {} through {}".format(name, low, high))
    return value


def _pin(pin):
    return _integer(pin, 0, 3, "pin")


def _flag(value, name):
    if not isinstance(value, bool):
        raise ValueError(name + " must be boolean")
    return value


def reverse_byte(value):
    value = _integer(value, 0, 255, "byte")
    return int("{:08b}".format(value)[::-1], 2)


def halt(): return 0x0000
def trap(): return 0x0001
def out(value): return 0x1000 | _integer(value, 0, 15, "output mask")
def wait(additional): return 0x2000 | _integer(additional, 0, 4095, "additional clocks")
def jump(address, profile="legacy-v1"):
    return 0x3000 | _integer(address, 0, get_profile(profile)["program_words"] - 1, "address")
def load(value): return 0x4000 | _integer(value, 0, 255, "TX byte")
def copy_rx(reverse=False): return 0x4300 if _flag(reverse, "reverse") else 0x4100
def acc_load(value): return 0x4400 | _integer(value, 0, 255, "accumulator byte")
def acc_xor_rx(): return 0x4500
def acc_add_rx(): return 0x4600
def crc_msb(polynomial): return 0x4700 | _integer(polynomial, 0, 255, "CRC polynomial")
def crc_lsb(polynomial): return 0x4800 | _integer(polynomial, 0, 255, "reflected CRC polynomial")
def tx_from_acc(): return 0x4900
def rx_from_acc(): return 0x4A00


# Word accumulator W is private to each engine. Pair order is ACC:RX.
def word_clear(): return 0x4B00
def word_ones(): return 0x4B01
def word_load(): return 0x4B02
def word_read(): return 0x4B03
def word_add(): return 0x4B04
def word_crc16(): return 0x4B05


def data_load(address):
    """Read a shared 16-bit word into the accumulator (high) and RX (low)."""
    return 0x4C00 | _integer(address, 0, 511, "shared SRAM address")

def data_store(address):
    """Store the accumulator (high) and RX (low) as one shared word."""
    return 0x4E00 | _integer(address, 0, 511, "shared SRAM address")


def shift(pin, enable=False, invert=False): return 0x5000 | _pin(pin) | (4 if _flag(enable, "enable") else 0) | (8 if _flag(invert, "invert") else 0)
def count(value): return 0x6000 | _integer(value, 1, 255, "loop count")
def loop(address, profile="legacy-v1"):
    return 0x7000 | _integer(address, 0, get_profile(profile)["program_words"] - 1, "address")
def wait_pin(pin, level): return 0x8000 | _pin(pin) | (_integer(level, 0, 1, "level") << 2)
def edge_shift(src, level, dst):
    """Wait for src to transition to level, write TX bit 0 to dst, then shift TX."""
    return 0x8100 | (_pin(dst) << 3) | (_integer(level, 0, 1, "level") << 2) | _pin(src)

def in_bit(pin, right=False): return 0x9000 | _pin(pin) | (4 if _flag(right, "right") else 0)
def skip_ne(value): return 0xA000 | _integer(value, 0, 255, "comparison byte")
def direction(mask): return 0xB000 | _integer(mask, 0, 15, "enable mask")
def jump_pin(pin, level, address, profile="legacy-v1"):
    address = _integer(address, 0, get_profile(profile)["program_words"] - 1, "address")
    return (0xC000 | _pin(pin) << 6 | _integer(level, 0, 1, "level") << 8
            | (address & 63) | ((address >> 6) << 9))
def pause(): return 0xD000
def limit(units): return 0xE000 | _integer(units, 0, 4095, "watchdog units")
def set_pin(pin, value, enable=False):
    return 0xF000 | _pin(pin) | (_integer(value, 0, 1, "value") << 2) | (8 if _flag(enable, "enable") else 0)


@dataclass
class Program:
    words: List[int]
    labels: Dict[str, int]
    instruction_set: str = BASE_INSTRUCTION_SET


def validate_words(words, profile="legacy-v1", *, labels=None, allow_terminal_pause=False,
                   instruction_set=BASE_INSTRUCTION_SET):
    """Return a checked copy of a final instruction image.

    Every label is a possible host entry and must name a loaded word. This
    checks encodings and conservative control flow, not protocol behavior or
    termination. Call it after any patch to an assembled image. Deliberately
    invalid test images must be constructed separately from normal firmware.
    Each ISA includes its predecessors. Shared data instructions additionally
    require the four-engine profile, even on a 512-word program store.
    """
    selected_isa = validate_instruction_set(instruction_set, profile)
    _flag(allow_terminal_pause, "allow_terminal_pause")
    capacity = get_profile(profile)["program_words"]
    try:
        words = list(islice(words, capacity + 1))
    except TypeError as error:
        raise ValueError("program must be an iterable of instruction words") from error
    if not 1 <= len(words) <= capacity:
        raise ValueError("program must contain one through %d words" % capacity)
    labels = {} if labels is None else labels
    # JPIN uses the six low address bits plus bits above the pin/level fields.
    upper_address_mask = (capacity - 1) & ~63
    pin_branch_mask = 511 | (upper_address_mask << 3)
    masks = (0, 15, 4095, capacity - 1, 0, 15, 255, capacity - 1,
             7, 7, 255, 15, pin_branch_mask, 0, 4095, 15)
    branches = {}
    for pc, word in enumerate(words):
        _integer(word, 0, 65535, "instruction")
        op, arg = word >> 12, word & 4095
        valid = not arg & ~masks[op]
        if op == 0:
            valid = arg in (0, 1)  # HALT and the documented explicit TRAP.
        elif op == 4:
            valid = arg < 256 or arg in (0x100, 0x300)
            if selected_isa != BASE_INSTRUCTION_SET:
                valid = valid or (arg >> 8 in (4, 7, 8)) or arg in (0x500, 0x600, 0x900, 0xA00)
            if selected_isa == WORD_INSTRUCTION_SET:
                valid = valid or 0xB00 <= arg <= 0xB05
            if supports_instruction_set(selected_isa, SHARED_INSTRUCTION_SET):
                valid = valid or arg >= 0xC00
        elif op == 6:
            valid = valid and arg != 0
        elif op == 8 and supports_instruction_set(selected_isa, EDGE_INSTRUCTION_SET):
            valid = valid or 0x100 <= arg <= 0x11F
        if not valid:
            raise ValueError("reserved instruction at word %d: %04x" % (pc, word))
        if op in (3, 7, 12):
            target = ((arg & 63) | ((arg >> 3) & upper_address_mask)) if op == 12 else arg
            if target >= len(words):
                raise ValueError("branch at word %d targets unwritten word %d" % (pc, target))
            branches[pc] = target

    for name, pc in labels.items():
        _integer(pc, 0, len(words) - 1, "host entry label %r" % name)
    pending = [0] + list(labels.values())
    seen = set()
    while pending:
        pc = pending.pop()
        if pc in seen:
            continue
        seen.add(pc)
        op = words[pc] >> 12
        if op == 0:  # HALT/TRAP never fetch the following word.
            continue
        if op == 13 and pc + 1 == len(words) and allow_terminal_pause:
            continue
        following = [branches[pc]] if op == 3 else [pc + 1]
        if op in (7, 12):
            following.append(branches[pc])
        elif op == 10:
            following.append(pc + 2)
        for target in following:
            if target >= len(words):
                raise ValueError("execution from word %d reaches unwritten word %d" % (pc, target))
            pending.append(target)
    return words


class Assembler:
    """Resolve labels and reject invalid encodings or unloaded control flow.

    This is a conservative structural check, not protocol or termination proof:
    both outcomes of conditional instructions are possible, and every label
    is a host entry point that must name a loaded word. Loops and explicit
    TRAP are legal. The default base-v1 ISA preserves the frozen encodings.
    Select byte-ops-v1 for byte arithmetic or edge-shift-v1 to add edge shifts.
    """
    def __init__(self, profile="legacy-v1", *, instruction_set=BASE_INSTRUCTION_SET):
        self.profile = get_profile(profile)
        self.instruction_set = validate_instruction_set(instruction_set, profile)
        self.words = []
        self.labels = {}
        self.fixups = []

    def emit(self, *words):
        for word in words:
            _integer(word, 0, 65535, "instruction")
        self.words.extend(words)

    def label(self, name):
        if name in self.labels:
            raise ValueError("duplicate label: " + name)
        self.labels[name] = len(self.words)

    def branch(self, opcode, label, pin=0, level=0):
        if opcode not in ("jmp", "loop", "jpin"):
            raise ValueError("unsupported branch: " + opcode)
        self.fixups.append((len(self.words), opcode, label, pin, level))
        self.emit(0)

    def finish(self, *, allow_terminal_pause=False):
        """Assemble, checking ordinary RESUME as well as execution from START.

        A terminal PAUSE needs an explicit exception only when the host stops
        or sets a loaded PC before resuming, or a test deliberately checks the
        ensuing invalid fetch. The exception permits no other unloaded path.
        """
        _flag(allow_terminal_pause, "allow_terminal_pause")
        if not 1 <= len(self.words) <= self.profile["program_words"]:
            raise ValueError("program must contain one through %d words" % self.profile["program_words"])
        words = list(self.words)
        for index, opcode, label, pin, level in self.fixups:
            if label not in self.labels:
                raise ValueError("undefined label: " + label)
            address = self.labels[label]
            words[index] = (jump_pin(pin, level, address, self.profile["name"]) if opcode == "jpin"
                            else {"jmp": jump, "loop": loop}[opcode](address, self.profile["name"]))
        words = validate_words(words, self.profile["name"], labels=self.labels,
                               allow_terminal_pause=allow_terminal_pause,
                               instruction_set=self.instruction_set)
        return Program(words, dict(self.labels), self.instruction_set)


def _watchdog(value):
    return limit(_integer(value, 1, 4095, "watchdog units"))


def _require_transfer_budget(watchdog, transfer_clocks, protocol):
    """Keep 256 clocks after PAUSE for bounded host readback (not an idle promise).

    The SPI bound is exact from the LIMIT through PAUSE. The I2C bound is
    conservative for an initially idle bus, immediate ACK, no stretching and
    the core's two-stage input synchronizer. External stalls consume the same
    LIMIT budget and are deliberately not accepted as unbounded guarantees.
    """
    units = _integer(watchdog, 1, 4095, "watchdog units")
    required = transfer_clocks + 256
    if units * 256 <= required:
        minimum_units = required // 256 + 1
        raise ValueError(f"{protocol} requires watchdog >= {minimum_units} units "
                         f"for this timing and 256 host-readback clocks")


def uart_rx_program(period, pin=0, watchdog=256, profile="legacy-v1"):
    """Receive one 8-N-1 byte, check start/stop centers, PAUSE with RX.

    Period is in core clocks, 6..4097. Input synchronization delays the entire
    observation consistently. There is no baud recovery or oversampling.
    """
    period = _integer(period, 6, 4097, "bit period")
    pin = _pin(pin)
    p = Assembler(profile)
    p.emit(direction(0), _watchdog(watchdog), wait_pin(pin, 1), wait_pin(pin, 0),
           wait(period // 2 - 2))
    p.branch("jpin", "start_ok", pin, 0)
    p.emit(trap())
    p.label("start_ok")
    p.emit(count(8), wait(period - 3))
    p.label("data")
    p.emit(in_bit(pin, right=True), wait(period - 3))
    p.branch("loop", "data")
    p.branch("jpin", "stop_ok", pin, 1)
    p.emit(trap())
    p.label("stop_ok")
    p.emit(pause(), halt())
    return p.finish().words


def spi_master_program(tx, half_period=20, watchdog=256, profile="legacy-v1"):
    """One mode-0 full-duplex byte; release CS, then PAUSE with received RX.

    MOSI/MISO/SCLK/CS are P0/P1/P2/P3. Steady SCLK high and low intervals
    are half_period clocks. The first low interval includes initialization.
    The watchdog must fit 17*half_period+4 transfer clocks plus 256 readback
    clocks; use a larger budget if host readback takes longer.
    """
    half_period = _integer(half_period, 6, 4097, "half period")
    _require_transfer_budget(watchdog, 17 * half_period + 4, "SPI master")
    p = Assembler(profile)
    p.emit(out(8), direction(13), _watchdog(watchdog), load(reverse_byte(tx)),
           count(8), set_pin(3, 0))
    p.label("bit")
    p.emit(shift(0), wait(half_period - 4), set_pin(2, 1),
           wait(half_period - 3), in_bit(1), set_pin(2, 0))
    p.branch("loop", "bit")
    p.emit(wait(half_period - 2), set_pin(3, 1), pause(), halt())
    return p.finish().words


def spi_target_program(watchdog=256, profile="legacy-v1"):
    """Receive one mode-0 command, return that byte during the next eight clocks.

    MOSI/MISO/SCLK/CS are P0/P1/P2/P3. Peer high/low phases must each be at
    least 12 core clocks. CS must stay low across both bytes. Partial-frame
    deselection is unsupported; the watchdog provides eventual release.
    RX retains the command for readback. Initial command-time MISO is zero.
    """
    p = Assembler(profile)
    p.emit(out(0), direction(0), _watchdog(watchdog), wait_pin(3, 1), wait_pin(3, 0),
           set_pin(1, 1, enable=True), count(8))
    p.label("receive")
    p.emit(wait_pin(2, 0), wait_pin(2, 1), in_bit(0))
    p.branch("loop", "receive")
    p.emit(copy_rx(reverse=True), count(8))
    p.label("reply")
    p.emit(wait_pin(2, 0), shift(1), wait_pin(2, 1))
    p.branch("loop", "reply")
    p.emit(wait_pin(2, 0), set_pin(1, 0, enable=True), wait_pin(3, 1), pause(), halt())
    return p.finish().words


def _i2c_start(p, half, watchdog):
    p.emit(out(0), direction(0), _watchdog(watchdog), wait_pin(0, 1), wait_pin(1, 1),
           set_pin(0, 1, enable=True), wait(half - 1), set_pin(1, 1, enable=True))


def _i2c_tx(p, byte, half, label):
    p.emit(load(reverse_byte(byte)), count(8))
    p.label(label)
    p.emit(shift(0, enable=True, invert=True), wait(half - 1),
           set_pin(1, 0, enable=True), wait_pin(1, 1), wait(half - 1),
           set_pin(1, 1, enable=True))
    p.branch("loop", label)
    # Ninth clock belongs to the target. A high SDA is NACK, which traps.
    p.emit(set_pin(0, 0, enable=True), wait(half - 1), set_pin(1, 0, enable=True),
           wait_pin(1, 1), wait(half - 1))
    p.branch("jpin", "nack", 0, 1)
    p.emit(set_pin(1, 1, enable=True))


def _i2c_stop(p, half):
    p.emit(set_pin(0, 1, enable=True), wait(half - 1), set_pin(1, 0, enable=True),
           wait_pin(1, 1), wait(half - 1), set_pin(0, 0, enable=True),
           wait(half - 1), pause(), halt())
    p.label("nack")
    p.emit(trap())


def i2c_write_program(address, data, half_period=100, watchdog=256, profile="legacy-v1"):
    """Single-controller START, address+W, one data byte, STOP, PAUSE.

    P0=SDA, P1=SCL. Open-drain directions only; checks both ACKs and observes
    SCL after every release, including clock stretching. NACK faults/releases.
    Half-period is a minimum phase-delay budget, not an exact SCL period.
    The default 100-clock budget gives roughly 100 kHz at a 20 MHz core clock.
    The accepted minimum of four clocks is an engine-test bound, not an I2C
    compliance guarantee. Pad rise/fall times still require physical validation.
    Bus must be idle before arming; arbitration/repeated START are unsupported.
    The watchdog must exceed 40*half_period+160 no-stretch transfer clocks
    plus 256 readback clocks. Stretching consumes additional budget.
    """
    address = _integer(address, 0, 127, "address")
    data = _integer(data, 0, 255, "data")
    half = _integer(half_period, 4, 4096, "half period")
    _require_transfer_budget(watchdog, 40 * half + 160, "I2C")
    p = Assembler(profile)
    _i2c_start(p, half, watchdog)
    _i2c_tx(p, address << 1, half, "address")
    _i2c_tx(p, data, half, "data")
    _i2c_stop(p, half)
    return p.finish().words


def i2c_read_program(address, half_period=100, watchdog=256, profile="legacy-v1"):
    """START, address+R, one received byte, controller NACK, STOP, PAUSE.

    Same timing defaults and electrical/transaction restrictions as
    i2c_write_program, including its engine-test minimum of four clocks.
    RX contains the data byte; a missing target address ACK faults instead
    of receiving.
    """
    address = _integer(address, 0, 127, "address")
    half = _integer(half_period, 4, 4096, "half period")
    _require_transfer_budget(watchdog, 40 * half + 160, "I2C")
    p = Assembler(profile)
    _i2c_start(p, half, watchdog)
    _i2c_tx(p, (address << 1) | 1, half, "address")
    p.emit(count(8))
    p.label("receive")
    p.emit(wait(half - 1), set_pin(1, 0, enable=True), wait_pin(1, 1),
           wait(half - 1), in_bit(0), set_pin(1, 1, enable=True))
    p.branch("loop", "receive")
    # SDA was released for the address ACK and remains released: send NACK.
    p.emit(wait(half - 1), set_pin(1, 0, enable=True), wait_pin(1, 1),
           wait(half - 1), set_pin(1, 1, enable=True))
    _i2c_stop(p, half)
    return p.finish().words


def breakpoint_swd_program(address, data_bytes=1, watchdog=256, profile="legacy-v1"):
    """Return Program(words, labels) for a bounded I2C hold and SWD helpers.

    Initial PAUSE allows SWD setup, then host control7 selects 'monitor'.
    Address+W must match; count 1..28 uninterrupted, acknowledged data bytes.
    Hold after the selected eighth falling edge, before its ACK. STOP/restart,
    NACK and malformed traffic are unsupported and require the fixture contract.
    All helper exits reach 'park' (PAUSE). TX/RX count and TX data are staged by
    host controls8/6; count must be1..8. 'swd_release' emits one released-data
    turnaround clock. 'release_hold' releases only SCL. The LIMIT watchdog
    continues through host calls and pauses; entering monitor arms it anew.
    """
    address = _integer(address, 0, 127, "address")
    data_bytes = _integer(data_bytes, 1, 28, "data byte count")
    p = Assembler(profile)
    p.emit(out(0), direction(0), _watchdog(watchdog))
    p.label("bootstrap")
    p.emit(pause())
    p.label("monitor")
    p.emit(_watchdog(watchdog), wait_pin(0, 1), wait_pin(1, 1), wait_pin(0, 0))
    p.branch("jpin", "address", 1, 1)
    p.emit(trap())
    p.label("address")
    p.emit(count(8))
    p.label("address_bit")
    p.emit(wait_pin(1, 0), wait_pin(1, 1), in_bit(0))
    p.branch("loop", "address_bit")
    p.emit(skip_ne(address << 1))
    p.branch("jmp", "matched")
    p.emit(trap())
    p.label("matched")
    p.emit(count(data_bytes * 9))
    p.label("clock")
    p.emit(wait_pin(1, 0), wait_pin(1, 1))
    p.branch("loop", "clock")
    p.emit(wait_pin(1, 0), set_pin(1, 1, enable=True))
    p.label("park")
    p.emit(pause())
    p.branch("jmp", "park")
    p.label("swd_tx")
    p.emit(set_pin(3, 0), set_pin(3, 1, enable=True), set_pin(2, 1, enable=True))
    p.label("swd_tx_bit")
    p.emit(shift(2), set_pin(3, 1), wait(3), set_pin(3, 0), wait(3))
    p.branch("loop", "swd_tx_bit")
    p.branch("jmp", "park")
    p.label("swd_rx")
    p.emit(set_pin(3, 0), set_pin(3, 1, enable=True), set_pin(2, 0, enable=True))
    p.label("swd_rx_bit")
    p.emit(set_pin(3, 1), wait(3), in_bit(2, right=True), set_pin(3, 0), wait(3))
    p.branch("loop", "swd_rx_bit")
    p.branch("jmp", "park")
    p.label("swd_release")
    p.emit(set_pin(3, 0), set_pin(3, 1, enable=True), set_pin(2, 0, enable=True),
           wait(3), set_pin(3, 1), wait(3), set_pin(3, 0), wait(3))
    p.branch("jmp", "park")
    p.label("release_hold")
    p.emit(set_pin(1, 0, enable=True))
    p.branch("jmp", "park")
    return p.finish()
