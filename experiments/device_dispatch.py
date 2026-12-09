"""Matched dispatch-only models; neither model executes device actions.

Both capture the same 28-bit request and select a downstream bundle plus an
accept bit. RuleDispatcher is a four-entry parallel priority-table model with
one-cycle latency. CpuDispatcher is an ordinary sequential accumulator CPU:
every 16-bit instruction or immediate fetch consumes a separate step.

CPU encoding (all unlisted bits must be zero):
  1000 LOAD_LO; 2000 LOAD_HI; 3000 ANDI + literal; 4000 CMPI + literal;
  5000|addr6 BNE; 6000|addr6 JMP; 7000|accept<<3|bundle3 SELECT;
  8000|addr6 BEQ. LOAD and AND set the zero flag. CMPI sets equality without
  changing the accumulator. Branches consume one cycle whether taken or not.
SELECT completes the request. There are no context-dependent Python hooks.

Context: event[2:0], address[10:3], value[26:11], captured_busy[27].
Rule: mask[27:0], match[55:28], bundle[58:56], accept[59], valid[60].
Rules are canonical: match may not set bits outside mask. Bits63:61 are zero.
The first matching valid rule wins; no match returns SELECT(bundle0,False).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


CONTEXT_BITS = 28
CONTEXT_MASK = (1 << CONTEXT_BITS) - 1
READ, WRITE, FINISH = 0, 1, 2
LOAD_LO = 0x1000
LOAD_HI = 0x2000
ANDI = 0x3000
CMPI = 0x4000
BNE = 0x5000
JMP = 0x6000
SELECT = 0x7000
BEQ = 0x8000


def _uint(value, bits, name):
    if type(value) is not int or not 0 <= value < 1 << bits:
        raise ValueError(f"{name} must be an unsigned {bits}-bit integer")
    return value


def _boolean(value, name):
    if type(value) is not bool:
        raise ValueError(f"{name} must be boolean")
    return value


def encode_context(event, address=0, value=0, busy=False):
    return (_uint(event, 3, "event") | _uint(address, 8, "address") << 3 |
            _uint(value, 16, "value") << 11 | int(_boolean(busy, "busy")) << 27)


@dataclass(frozen=True)
class Rule:
    mask: int
    match: int
    bundle: int
    accept: bool
    valid: bool


def encode_rule(mask, match, bundle=0, accept=False, valid=True):
    mask = _uint(mask, 28, "mask")
    match = _uint(match, 28, "match")
    if match & ~mask:
        raise ValueError("match has bits outside mask")
    return (mask | match << 28 | _uint(bundle, 3, "bundle") << 56 |
            int(_boolean(accept, "accept")) << 59 |
            int(_boolean(valid, "valid")) << 60)


def decode_rule(word):
    word = _uint(word, 64, "rule word")
    if word >> 61:
        raise ValueError("reserved rule bits63:61 must be zero")
    mask, match = word & CONTEXT_MASK, (word >> 28) & CONTEXT_MASK
    if match & ~mask:
        raise ValueError("match has bits outside mask")
    return Rule(mask, match, (word >> 56) & 7, bool(word & 1 << 59), bool(word & 1 << 60))


def select(bundle=0, accept=False):
    return SELECT | _uint(bundle, 3, "bundle") | int(_boolean(accept, "accept")) << 3


def branch(opcode, address):
    if opcode not in (BNE, BEQ, JMP):
        raise ValueError("branch opcode must be BNE, BEQ or JMP")
    return opcode | _uint(address, 6, "branch address")


class _Dispatcher:
    def __init__(self):
        self.context = 0
        self.ready = False
        self.busy = False
        self.accept = False
        self.bundle = 0
        self.cycles = 0

    def submit(self, context):
        context = _uint(context, CONTEXT_BITS, "context")
        if self.busy:
            raise RuntimeError("dispatch request is already in progress")
        self.context = context
        self.ready = False
        self.busy = True
        self.accept = False
        self.bundle = 0
        self.cycles = 0

    def _complete(self, bundle, accept):
        self.bundle, self.accept = bundle, accept
        self.ready, self.busy = True, False


class RuleDispatcher(_Dispatcher):
    """One step models all four comparisons plus the priority selection."""

    word_bits = 64
    capacity_words = 4
    max_rules = 4

    def __init__(self, words: Iterable[int]):
        super().__init__()
        self.words = tuple(words)
        if len(self.words) > self.capacity_words:
            raise ValueError("rule dispatcher supports at most four rules")
        self.rules = tuple(decode_rule(word) for word in self.words)

    @property
    def accounting(self):
        return dict(program_words=len(self.words), word_bits=self.word_bits,
                    used_program_bits=len(self.words) * self.word_bits,
                    capacity_words=self.capacity_words,
                    capacity_program_bits=self.capacity_words * self.word_bits,
                    live_rule_field_capacity_bits=self.capacity_words * 61,
                    captured_context_bits=28, result_bits=5, busy_bits=1,
                    comparison_width_bits=28, parallel_comparators=4,
                    excludes="Diagnostic cycle counter, loader, action datapath and physical implementation")

    @property
    def program_bits(self):
        return len(self.words) * self.word_bits

    def step(self):
        if not self.busy:
            return
        self.cycles += 1
        for rule in self.rules:
            if rule.valid and self.context & rule.mask == rule.match:
                self._complete(rule.bundle, rule.accept)
                return
        self._complete(0, False)


class CpuDispatcher(_Dispatcher):
    """Encoded 16-bit accumulator CPU, with one fetched word per step."""

    word_bits = 16
    capacity_words = 64

    def __init__(self, words: Iterable[int]):
        super().__init__()
        self.words = tuple(_uint(word, 16, "CPU word") for word in words)
        if not 1 <= len(self.words) <= self.capacity_words:
            raise ValueError("CPU program must contain one through64 words")
        self.instruction_starts = self._validate()
        self.pc = 0
        self.accumulator = 0
        self.equal = False
        self._immediate_opcode = None

    def _validate(self):
        starts, branches, fallthroughs = set(), [], []
        pc = 0
        while pc < len(self.words):
            starts.add(pc)
            word, index = self.words[pc], pc
            opcode, arg = word & 0xf000, word & 0x0fff
            if opcode in (LOAD_LO, LOAD_HI, ANDI, CMPI):
                if arg:
                    raise ValueError(f"reserved CPU operand at word{pc}")
                pc += 2 if opcode in (ANDI, CMPI) else 1
                if pc > len(self.words):
                    raise ValueError(f"missing immediate at word{index}")
                fallthroughs.append((index, pc))
            elif opcode in (BNE, BEQ, JMP):
                if arg & ~63:
                    raise ValueError(f"reserved branch bits at word{pc}")
                branches.append((index, arg))
                pc += 1
                if opcode != JMP:
                    fallthroughs.append((index, pc))
            elif opcode == SELECT:
                if arg & ~15:
                    raise ValueError(f"reserved SELECT bits at word{pc}")
                pc += 1
            else:
                raise ValueError(f"unsupported CPU opcode at word{pc}")
        for origin, target in branches + fallthroughs:
            if target not in starts:
                raise ValueError(f"word{origin} targets non-instruction address{target}")
        return frozenset(starts)

    @property
    def accounting(self):
        return dict(program_words=len(self.words), instructions=len(self.instruction_starts),
                    immediate_words=len(self.words) - len(self.instruction_starts),
                    word_bits=self.word_bits, used_program_bits=len(self.words) * self.word_bits,
                    capacity_words=self.capacity_words,
                    capacity_program_bits=self.capacity_words * self.word_bits,
                    captured_context_bits=28, accumulator_bits=16, pc_bits=6,
                    equality_flag_bits=1, immediate_phase_bits=2, result_bits=5, busy_bits=1,
                    comparison_width_bits=16, parallel_comparators=1,
                    excludes="Diagnostic cycle counter, loader, action datapath and physical implementation")

    @property
    def program_bits(self):
        return len(self.words) * self.word_bits

    def submit(self, context):
        super().submit(context)
        self.pc, self.accumulator = 0, 0
        self.equal, self._immediate_opcode = False, None

    def step(self):
        if not self.busy:
            return
        self.cycles += 1
        word = self.words[self.pc]
        self.pc += 1
        if self._immediate_opcode is not None:
            if self._immediate_opcode == ANDI:
                self.accumulator &= word
                self.equal = self.accumulator == 0
            else:
                self.equal = self.accumulator == word
            self._immediate_opcode = None
            return
        opcode, arg = word & 0xf000, word & 0x0fff
        if opcode == LOAD_LO:
            self.accumulator = self.context & 0xffff
            self.equal = self.accumulator == 0
        elif opcode == LOAD_HI:
            self.accumulator = self.context >> 16
            self.equal = self.accumulator == 0
        elif opcode in (ANDI, CMPI):
            self._immediate_opcode = opcode
        elif opcode == BNE:
            if not self.equal:
                self.pc = arg
        elif opcode == BEQ:
            if self.equal:
                self.pc = arg
        elif opcode == JMP:
            self.pc = arg
        elif opcode == SELECT:
            self._complete(arg & 7, bool(arg & 8))
        else:
            raise AssertionError("Constructor admitted an unknown opcode")


def compile_rules(rules: Iterable[int]):
    """Compile priority rules into real CPU instructions, preserving order.

    This is a baseline compiler, not the CPU's execution mechanism. Empty
    halves are skipped; complete-half masks omit AND; comparisons against
    zero use the zero flag already produced by LOAD/AND. Disabled and
    unreachable-after-catchall rules need no instructions. Every remaining
    test loads a context half, masks it, compares and branches on failure.
    """
    decoded = RuleDispatcher(rules).rules
    words = []
    for rule in decoded:
        if not rule.valid:
            continue
        failures = []
        for shift_bits, load_opcode, available_mask in ((0, LOAD_LO, 0xffff), (16, LOAD_HI, 0xfff)):
            mask = (rule.mask >> shift_bits) & available_mask
            match = (rule.match >> shift_bits) & available_mask
            if not mask:
                continue
            words.append(load_opcode)
            if mask != available_mask:
                words.extend((ANDI, mask))
            if match:
                words.extend((CMPI, match))
            failures.append(len(words))
            words.append(0)  # Filled with a genuine BNE instruction below.
        words.append(select(rule.bundle, rule.accept))
        if not failures:
            CpuDispatcher(words)
            return words
        for index in failures:
            words[index] = branch(BNE, len(words))
    words.append(select())
    CpuDispatcher(words)
    return words


class _ProgramBuilder:
    def __init__(self):
        self.words, self.labels, self.fixups = [], {}, []

    def emit(self, *words):
        self.words.extend(words)

    def label(self, name):
        if name in self.labels:
            raise ValueError("duplicate assembly label")
        self.labels[name] = len(self.words)

    def jump(self, opcode, label):
        self.fixups.append((len(self.words), opcode, label))
        self.words.append(0)

    def finish(self):
        for index, opcode, label in self.fixups:
            self.words[index] = branch(opcode, self.labels[label])
        CpuDispatcher(self.words)
        return self.words


def profile_program(name):
    """Hand-assembled ordinary decision trees for the two matched profiles.

    This function runs only when building the downloaded program. The CPU
    subsequently receives only its returned encoded words and does not know
    which profile was selected. Fixed bundle IDs match the shared action-bank
    contracts: sensor READ0/READ1/one-shot/shutdown=1/2/3/4; FIFO
    READ0/READ1/FINISH0/FINISH1=1/2/3/0, all accepted.
    """
    p = _ProgramBuilder()
    p.emit(LOAD_LO, ANDI, 0x07ff)  # Share event/address extraction across rules.
    p.jump(BEQ, "read0")
    p.emit(CMPI, 8)
    p.jump(BEQ, "read1")
    if name == "sensor":
        p.emit(CMPI, 9)  # Only WRITE,address1 reaches configuration validation.
        p.jump(BNE, "reject")
        # Value bits0,1,4 must be zero. Bits2,3 (polarity/DR) are unconstrained.
        p.emit(LOAD_LO, ANDI, 0x9800)
        p.jump(BNE, "reject")
        # Raw high context includes captured busy at bit11. Equality with60
        # simultaneously checks one-shot mode, other value bits and idle.
        p.emit(LOAD_HI, CMPI, 0x0060)
        p.jump(BEQ, "oneshot")
        # Shutdown is allowed while busy: remove only that captured flag.
        p.emit(ANDI, 0x07ff, CMPI, 0x0020)
        p.jump(BNE, "reject")
        p.emit(select(4, True))
        p.label("oneshot")
        p.emit(select(3, True))
    elif name == "fifo":
        p.emit(CMPI, 2)
        p.jump(BEQ, "finish0")
        p.emit(CMPI, 10)
        p.jump(BNE, "reject")
        p.emit(select(0, True))
        p.label("finish0")
        p.emit(select(3, True))
    else:
        raise ValueError("unknown control profile")
    p.label("reject")
    p.emit(select())
    p.label("read0")
    p.emit(select(1, True))
    p.label("read1")
    p.emit(select(2, True))
    return p.finish()
