# SPDX-License-Identifier: Apache-2.0
"""Compile the captured read responses into one online I2C target."""

from collections import Counter, defaultdict
import sys

from corpus import ROOT, hints, require

sys.path.insert(0, str(ROOT))
from tools import protocol_program as op
from tools.hardware_profile import WIDE

SDA, SCL, HINT = 0, 1, 2
CURRENT, FIRST, SECOND, POSITION = range(4)  # shared SRAM words
HIGH, LOW = op.wait_pin(SCL, 1), op.wait_pin(SCL, 0)
DRIVE, RELEASE = op.direction(1), op.direction(0)


def training(cases):
    """One counter per run. Only the nonconstant read stream advances it."""
    options = hints(cases)
    examples = {}
    addresses = set()
    for name, case in cases.items():
        history, reads = [], defaultdict(list)
        for req in case.calls:
            addresses.add(req.address)
            if req.command and len(history) < 2:
                history.append(req.command[0])
            if req.reply != b"":
                # All readers that issue bare reads in this corpus have a
                # dedicated address. There is no out-of-band length input.
                key = (2 * req.address + 1, req.command[0] if req.command else None)
                reads[key].append((tuple(history), req.reply))
        live = 0
        for key, events in reads.items():
            # RX length is a future host decision. Send zero padding only if
            # the controller actually ACKs and asks for the next byte.
            stream = tuple(None if r is None else r.rstrip(b"\0") for _, r in events)
            if not any(row is None or row for row in stream):
                stream = ()
            else:
                live += 1
            for prefix, _ in events:
                for h in options[name]:
                    features = (*key, *prefix, *(0 for _ in range(2 - len(prefix))), h)
                    require(examples.setdefault(features, stream) == stream, "prefix collision")
        require(live == 1, f"{name}: need exactly one advancing register")
    return addresses, examples


def assemble(cases):
    addresses, examples = training(cases)
    p = op.Assembler(WIDE, instruction_set=op.WORD_INSTRUCTION_SET)
    emit, label = p.emit, p.label

    def j(dest):
        p.branch("jmp", dest)

    def pin(i, v, dest):
        p.branch("jpin", dest, i, v)

    def eq(v, dest):
        emit(op.skip_ne(v))
        j(dest)

    def receive(n, tag):
        emit(op.count(n))
        label(tag)
        emit(HIGH, op.in_bit(SDA), LOW)
        p.branch("loop", tag)

    def ack():
        emit(LOW, DRIVE, HIGH, LOW, RELEASE)

    def send(tag):
        emit(op.count(8))
        label(tag)
        emit(op.shift(SDA, enable=True, invert=True), HIGH, LOW)
        p.branch("loop", tag)
        emit(RELEASE, HIGH)
        pin(SDA, 1, "done")
        emit(LOW)

    # Reset clears shared SRAM. W counts reads only on the selected stream.
    emit(op.out(0), RELEASE, op.word_clear())
    label("idle")
    emit(op.wait_pin(SDA, 1), HIGH, op.wait_pin(SDA, 0))
    pin(SCL, 0, "idle")
    label("start")
    emit(LOW)
    receive(7, "address")
    emit(HIGH, op.in_bit(SDA))  # classify during the eighth high time

    # Emit a small decision tree. Equal leaves share a reply generator.
    streams = {}
    branches = []

    def choose(items, field):
        if field and len(set(items.values())) == 1:
            lane = next(iter(items.values()))
            return streams.setdefault(lane, f"stream{len(streams)}")
        require(field < 5, "ambiguous reply")
        groups = defaultdict(dict)
        for key, stream in items.items():
            groups[key[field]][key] = stream
        if len(groups) == 1 and field != 0:
            return choose(items, field + 1)
        table = {v: choose(sub, field + 1) for v, sub in sorted(groups.items())}
        name = f"switch{len(branches)}"
        branches.append((name, field, table))
        return name

    root = choose(examples, 0)
    for addr in sorted(addresses):
        eq(addr * 2, "write")
    for name, field, table in reversed(branches):
        label(name)
        if field == 4:
            pin(HINT, 1, table[1])
            j(table[0])
            continue
        if field:
            emit(op.data_load((None, CURRENT, FIRST, SECOND)[field]))
        fallback = "nack"
        if field == 1 and len(table) >= 12:
            # Long auxiliary register lists all return zero. Do not infer
            # rejection of unobserved commands from a finite trace.
            fallback = streams[()]
        for value, dest in table.items():
            if dest != fallback:
                eq(value, dest)
        j(fallback)
    require(root == branches[-1][0], "address dispatch")

    label("write")
    ack()
    receive(8, "reg")
    emit(DRIVE, op.data_store(CURRENT), op.data_load(POSITION))
    eq(0, "first")
    eq(1, "second")
    j("written")
    for field, tag in ((FIRST, "first"), (SECOND, "second")):
        label(tag)
        emit(
            op.data_load(CURRENT),
            op.data_store(field),
            op.acc_load(field),
            op.rx_from_acc(),
            op.data_store(POSITION),
        )
        j("written")

    # After each write ACK, a high clock may be a data bit or the setup
    # before a repeated START or STOP. No transaction-end marker is wired.
    label("written")
    emit(HIGH, LOW, RELEASE)
    label("boundary")
    emit(HIGH)
    pin(SDA, 1, "one")
    for level, tag, dest in ((0, "zero", "idle"), (1, "one", "start")):
        label(tag)
        pin(SCL, 0, "payload")
        pin(SDA, 1 - level, tag + "change")
        j(tag)
        label(tag + "change")
        pin(SCL, 1, dest)
        j("payload")
    label("payload")
    receive(7, "remaining")
    ack()
    j("boundary")

    label("nack")
    emit(LOW, RELEASE, HIGH)
    label("done")
    emit(LOW)
    j("idle")

    def select(lane, offset):
        column = {
            i: row[offset] if len(row) > offset else 0
            for i, row in enumerate(lane, 1)
            if row is not None
        }
        default = Counter(column.values()).most_common(1)[0][0]
        emit(op.load(op.reverse_byte(default)))
        for i, value in column.items():
            if value != default:
                emit(op.skip_ne(i), op.load(op.reverse_byte(value)))

    for lane, tag in streams.items():
        label(tag)
        if not lane:
            ack()
            j("padding")
            continue
        emit(op.acc_load(1), op.rx_from_acc(), op.acc_load(0), op.word_add(), op.word_read())
        for i, row in enumerate(lane, 1):
            if row is None:
                eq(i, "nack")
        emit(LOW, DRIVE, HIGH)
        select(lane, 0)
        emit(LOW, RELEASE)
        width = max(len(r) for r in lane if r is not None)
        if width == 1:
            j("common")
        else:
            send(tag + "byte0")
            for k in range(1, width):
                select(lane, k)
                send(tag + "byte" + str(k))
            j("padding")
    label("common")
    send("head")
    label("padding")
    emit(op.load(0))
    send("tail")
    j("padding")
    return p.finish().words
