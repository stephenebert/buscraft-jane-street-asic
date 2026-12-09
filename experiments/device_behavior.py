"""Downloaded generic atomic actions plus alternative programmable dispatchers.

Cycle models only. See docs/programmed-device-contract.md. Operational methods
never branch on the device name. Both controllers use exactly this datapath;
the encoded profile builder is the only place specifying device behavior.
"""

from dataclasses import dataclass

from experiments.device_dispatch import CpuDispatcher, RuleDispatcher, profile_program
from experiments.device_rule_scan import ScanDispatcher

READ, WRITE, FINISH = range(3)
REG_WRITE, RESPONSE, ARM, STOP, QSNAP, QPOP, QPUSH = range(1, 8)
PASS, OR, AND, ADD, XOR = range(5)
INPUT, ZERO, ONE, QSTATUS, BUSY, QFLAGS = range(8, 14)


def uint(value, width, name):
    if type(value) is not int or not 0 <= value < (1 << width):
        raise ValueError(f"{name} must be an unsigned {width}-bit integer")
    return value


def context(event, address, value=0, busy=0):
    return (uint(event, 3, "event") | uint(address, 8, "address") << 3
            | uint(value, 16, "value") << 11 | uint(int(busy), 1, "busy") << 27)


def rule(event, address, bundle, value_mask=0, value=0, idle=False):
    uint(bundle, 3, "bundle ID"); uint(value_mask, 16, "value mask")
    if type(idle) is not bool or value & ~value_mask:
        raise ValueError("noncanonical rule")
    mask = 0x7FF | (value_mask << 11) | (int(idle) << 27)
    match = context(event, address, value)
    return mask | (match << 28) | (bundle << 56) | (1 << 59) | (1 << 60)


def action(op, dst=0, left=ZERO, right=ZERO, alu=PASS, mask=0xFFFF):
    """40-bit instruction, bits34..39 reserved; all fields have fixed widths."""
    return (uint(op, 4, "op") | uint(dst, 3, "dst") << 4
            | uint(left, 4, "left") << 7 | uint(right, 4, "right") << 11
            | uint(alu, 3, "alu") << 15 | uint(mask, 16, "mask") << 18)


def bundle(*operations):
    if len(operations) > 3:
        raise ValueError("at most three atomic operations per bundle")
    return sum(uint(op, 40, "operation") << (40 * i)
               for i, op in enumerate(operations)) | (len(operations) << 120)


def decode_bundle(word):
    uint(word, 128, "bundle")
    if word >> 122:
        raise ValueError("reserved bundle bits")
    count = (word >> 120) & 3
    if (word & ((1 << 120) - 1)) >> (40 * count):
        raise ValueError("nonzero unused action slot")
    decoded, written = [], {}
    resources = set()
    for i in range(count):
        raw = (word >> (40 * i)) & ((1 << 40) - 1)
        op, dst = raw & 15, (raw >> 4) & 7
        left, right, alu = (raw >> 7) & 15, (raw >> 11) & 15, (raw >> 15) & 7
        mask = (raw >> 18) & 65535
        if raw >> 34 or op not in range(1, 8) or left > QFLAGS or right > QFLAGS or alu > XOR:
            raise ValueError("invalid action encoding")
        if op == REG_WRITE:
            if written.get(dst, 0) & mask:
                raise ValueError("overlapping register writes in one bundle")
            written[dst] = written.get(dst, 0) | mask
        else:
            resource = "timer" if op in (ARM, STOP) else "queue" if op in (QSNAP, QPOP, QPUSH) else "response"
            if resource in resources or (op == QSNAP and "response" in resources):
                raise ValueError("multiple writes to a single atomic resource")
            resources.add(resource)
            if op == QSNAP:
                resources.add("response")
        decoded.append((op, dst, left, right, alu, mask))
    return tuple(decoded)


def output_lut(selectors, truth):
    if len(selectors) != 3:
        raise ValueError("three source/bit selectors required")
    word = uint(truth, 8, "truth") << 24
    for i, (source, bit) in enumerate(selectors):
        if source > QFLAGS:
            raise ValueError("invalid output source")
        word |= (uint(source, 4, "source") | uint(bit, 4, "bit") << 4) << (8 * i)
    return word


@dataclass(frozen=True)
class Program:
    rules: tuple
    cpu: tuple
    bundles: tuple
    registers: tuple
    period: int
    expiry_bundle: int
    start_timer: bool
    output: int

    def image(self):
        return dict(rules=[f"{v:016x}" for v in self.rules],
                    cpu=[f"{v:04x}" for v in self.cpu],
                    bundles=[f"{v:032x}" for v in self.bundles],
                    registers=list(self.registers), period=self.period,
                    expiry_bundle=self.expiry_bundle, start_timer=self.start_timer,
                    output=f"{self.output:08x}")


def make_program(name, *, old=0x0C80, new=0x0C81, period=310000, seed=0x1234):
    """Assembler/configuration step, not runtime behavior."""
    uint(old, 16, "old"); uint(new, 16, "new"); uint(seed, 16, "seed")
    uint(period, 19, "period")
    if not period:
        raise ValueError("period must be at least one clock")
    if name == "sensor":
        rules = (rule(READ, 0, 1), rule(READ, 1, 2),
                 rule(WRITE, 1, 3, 0xFFF3, 0x0C00, idle=True),
                 rule(WRITE, 1, 4, 0xFFF3, 0x0400))
        actions = (
            bundle(),
            bundle(action(RESPONSE, left=0), action(REG_WRITE, dst=2, mask=0x2000)),
            bundle(action(RESPONSE, left=2), action(REG_WRITE, dst=2, mask=0x2000)),
            bundle(action(REG_WRITE, dst=2, left=INPUT, mask=0x0C0C), action(ARM)),
            bundle(action(REG_WRITE, dst=2, left=INPUT, mask=0x0C0C), action(STOP)),
            bundle(action(REG_WRITE, dst=0, left=1),
                   action(REG_WRITE, dst=2, left=3, mask=0x2C00)),
        )
        registers = (old, new, 0x0404, 0x2400, 0, 0, 0, 0)
        # Index bits: ready, DR, polarity. Active=(ready & DR).
        truth = sum((int(bool(i & 1) and bool(i & 2)) if i & 4
                     else int(not (bool(i & 1) and bool(i & 2)))) << i for i in range(8))
        output = output_lut(((2, 13), (2, 2), (2, 3)), truth)
        expiry, start_timer = 5, False
    elif name == "fifo":
        rules = (rule(READ, 0, 1), rule(READ, 1, 2),
                 rule(FINISH, 0, 3), rule(FINISH, 1, 0))
        actions = (
            bundle(), bundle(action(QSNAP)), bundle(action(RESPONSE, left=QSTATUS)),
            bundle(action(QPOP)),
            bundle(action(QPUSH, left=0), action(REG_WRITE, dst=0, left=0, right=ONE, alu=ADD),
                   action(ARM)),
        )
        registers = (seed, 0, 0, 0, 0, 0, 0, 0)
        output = output_lut(((QFLAGS, 0), (ZERO, 0), (ZERO, 0)), 0x55)
        expiry, start_timer = 4, True
    else:
        raise ValueError("unknown downloaded profile")
    return Program(rules, tuple(profile_program(name)), actions,
                   registers, period, expiry, start_timer, output)


class Engine:
    """Shared finite-state datapath with no per-device execution branches."""

    def __init__(self, program="sensor", dispatcher="rules", **configuration):
        self.image = make_program(program, **configuration) if isinstance(program, str) else program
        p = self.image
        if (len(p.bundles) > 8 or len(p.registers) != 8
                or type(p.period) is not int or not 1 <= p.period < 2**19
                or type(p.start_timer) is not bool or type(p.expiry_bundle) is not int):
            raise ValueError("image exceeds common capacity")
        self.actions = tuple(decode_bundle(w) for w in p.bundles)
        if not 0 <= p.expiry_bundle < len(self.actions):
            raise ValueError("bad timer bundle")
        for value in p.registers:
            uint(value, 16, "register")
        uint(p.output, 32, "output config")
        if any(((p.output >> (8 * i)) & 15) > QFLAGS for i in range(3)):
            raise ValueError("bad output lookup selector")
        self.registers = list(p.registers)
        self.dispatcher = {"rules": RuleDispatcher, "cpu": CpuDispatcher, "scan": ScanDispatcher}[dispatcher](
            p.cpu if dispatcher == "cpu" else p.rules)
        self.kind = dispatcher
        self.tick = -1
        # First advance(0) does not decrement: first production is at period.
        self.remaining = p.period if p.start_timer else 0
        self.fifo = [0] * 8
        self.head = self.tail = self.count = 0
        self.overflow = False
        self.reserved = False
        self.response = 0
        self.input_value = 0
        self.pending = False
        self.prepared_tick = None
        self.events = []
        self.max_prepare_cycles = 0
        self.commits = 0

    @property
    def ready(self):
        return self.pending and self.dispatcher.ready

    @property
    def accept(self):
        return self.ready and self.dispatcher.accept

    def _sources(self):
        return self.registers + [self.input_value, 0, 1, self.count | (int(self.overflow) << 8),
                                 int(self.remaining != 0), int(self.count != 0)]

    @property
    def alert_level(self):
        sources = self._sources()
        index = 0
        for i in range(3):
            field = (self.image.output >> (8 * i)) & 255
            index |= ((sources[field & 15] >> (field >> 4)) & 1) << i
        return (self.image.output >> (24 + index)) & 1

    def _execute(self, bundle_id, reason):
        if not 0 <= bundle_id < len(self.actions):
            raise RuntimeError("selected undefined bundle")
        sources = self._sources()
        response = None
        for op, dst, left, right, alu, mask in self.actions[bundle_id]:
            a, b = sources[left], sources[right]
            value = (a if alu == PASS else a | b if alu == OR else a & b if alu == AND
                     else a + b if alu == ADD else a ^ b) & 0xFFFF
            if op == REG_WRITE:
                self.registers[dst] = (self.registers[dst] & ~mask) | (value & mask)
            elif op == RESPONSE:
                self.response = response = value
            elif op == ARM:
                self.remaining = self.image.period
            elif op == STOP:
                self.remaining = 0
            elif op == QSNAP:
                self.reserved = bool(self.count)
                self.response = response = self.fifo[self.head] if self.count else 0xFFFF
            elif op == QPOP:
                if self.reserved:
                    if not self.count:
                        raise RuntimeError("reserved head disappeared")
                    self.head = (self.head + 1) & 7
                    self.count -= 1
                self.reserved = False
            elif op == QPUSH:
                if self.count == 8:
                    self.overflow = True
                else:
                    self.fifo[self.tail] = value
                    self.tail = (self.tail + 1) & 7
                    self.count += 1
        self.events.append(dict(tick=self.tick, event=reason, bundle=bundle_id,
                                response=response, count=self.count,
                                remaining=self.remaining, registers=list(self.registers)))
        return response

    def advance(self, tick):
        if type(tick) is not int or tick != self.tick + 1:
            raise ValueError("advance must be consecutive from clock zero")
        self.tick = tick
        if tick and self.remaining:
            self.remaining -= 1
            if self.remaining == 0:
                self._execute(self.image.expiry_bundle, "expiry")
        if self.pending and not self.dispatcher.ready:
            self.dispatcher.step()
            if self.dispatcher.ready:
                self.max_prepare_cycles = max(self.max_prepare_cycles, tick - self.prepared_tick)

    def prepare(self, event, address, value=0):
        if self.pending:
            raise RuntimeError("serial request overflow")
        if self.tick < 0:
            raise RuntimeError("start the model clock before submitting")
        self.input_value = uint(value, 16, "value")
        self.dispatcher.submit(context(event, address, value, self.remaining != 0))
        self.pending = True
        self.prepared_tick = self.tick

    def commit(self):
        if not self.ready:
            raise RuntimeError("preparation missed commit deadline")
        if not self.accept:
            raise RuntimeError("rejected action cannot commit")
        self.pending = False
        self.commits += 1
        return self._execute(self.dispatcher.bundle, "commit")

    def cancel(self):
        self.pending = False
        # Dispatchers permit a fresh submit after cancellation, including while
        # an old handler has not retired. Reset only their control state.
        self.dispatcher = type(self.dispatcher)(self.image.cpu if self.kind == "cpu" else self.image.rules)

    def state(self):
        return dict(registers=list(self.registers), remaining=self.remaining,
                    fifo=[self.fifo[(self.head + i) & 7] for i in range(self.count)],
                    overflow=self.overflow, reserved=self.reserved, response=self.response,
                    alert_level=self.alert_level)
