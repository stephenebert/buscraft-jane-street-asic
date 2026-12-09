# SPDX-License-Identifier: Apache-2.0
"""Two independent loader images. The controller never supplies a reply byte."""
from experiments.build7.census.interface import new
from tools import protocol_program as op

DRIVERS = ("lm75", "lm73", "lm77", "lm92", "tmp103", "tmp108",
           "ad7414", "max1619", "ds1621", "sht21", "sht4x")
FAULTS = ("stale", "wrong", "zero", "nack", "late")
SDA, SCL, MEASURE, END_WRITE = range(4)


def profile(driver):
    addr = {"sht4x": 0x44, "sht21": 0x40, "max1619": 0x4c}.get(driver, 0x48)
    values = (24, 28, 31)
    if driver in ("sht21", "sht4x"):
        values = (0x61, 0x68, 0x70)
    if driver in ("lm73", "lm92"):
        values = (12, 14, 16)
    if driver == "lm77":
        values = (1, 2, 3)
    return addr, values


def phases(driver):
    faults = FAULTS + (("crc",) if driver == "sht4x" else ())
    return ["baseline"] + [p for fault in faults for p in (fault, "normal")]


def measurement(driver, tx, n):
    reg = {"ds1621": b"\xaa", "sht21": b"\xe3", "sht4x": b""}.get(driver, b"\0")
    return n and tx == reg


def crc(high):
    r = 255
    for byte in (high, 0):
        r ^= byte
        for _ in range(8):
            r = (r << 1 ^ (0x31 if r & 128 else 0)) & 255
    return r


def receive(p, label):
    p.emit(op.count(8))
    p.label(label)
    p.emit(op.wait_pin(SCL, 1), op.in_bit(SDA), op.wait_pin(SCL, 0))
    p.branch("loop", label)


def eq(p, value, label):
    p.emit(op.skip_ne(value))
    p.branch("jmp", label)


def target(driver):
    p = new()
    address, (initial, good, wrong) = profile(driver)
    read = 2 * address + 1
    p.emit(op.out(0), op.acc_load(0), op.limit(0))
    p.label("idle")
    p.emit(op.direction(0), op.wait_pin(SDA, 1), op.wait_pin(SCL, 1), op.wait_pin(SDA, 0))
    p.branch("jpin", "idle", SCL, 0)
    p.emit(op.wait_pin(SCL, 0))
    receive(p, "address")
    eq(p, read, "read")
    eq(p, read-1, "write")
    p.branch("jmp", "idle")

    def ack():
        p.emit(op.direction(1), op.wait_pin(SCL, 1), op.wait_pin(SCL, 0), op.direction(0))

    p.label("write")
    ack()
    p.label("more")
    receive(p, "command")
    ack()
    p.branch("jpin", "more", END_WRITE, 0)
    p.branch("jmp", "idle")

    def send(label, value, alternate=(), late=False):
        p.emit(op.load(op.reverse_byte(value)))
        for phase, val in alternate:
            p.emit(op.skip_ne((phase*read) & 255), op.load(op.reverse_byte(val)))
        p.emit(op.count(8))
        if late:
            eq(p, (10*read) & 255, "delay")
            p.branch("jmp", label)
            p.label("delay")
            # Leave SDA released on the first clock. Send the first seven
            # data bits on clocks 2..8, then rejoin the normal ACK schedule.
            p.emit(op.wait_pin(SCL, 1), op.wait_pin(SCL, 0), op.count(7))
        p.label(label)
        p.emit(op.shift(SDA, enable=True, invert=True), op.wait_pin(SCL, 1), op.wait_pin(SCL, 0))
        p.branch("loop", label)
        p.emit(op.direction(0), op.wait_pin(SCL, 1))
        p.branch("jpin", "done", SDA, 1)
        p.emit(op.wait_pin(SCL, 0))

    p.label("read")
    p.branch("jpin", "auxiliary", MEASURE, 0)
    # The odd read address increments an 8-bit accumulator independently
    # of guest time, write count and ancillary register reads.
    p.emit(op.acc_add_rx(), op.rx_from_acc())
    eq(p, (8*read) & 255, "nack")
    ack()
    changed = [(1, initial), (2, initial), (4, wrong), (6, 0)]
    send("high", good, changed, True)
    send("low", 0)
    if driver == "sht4x":
        send("tempcrc", crc(good), [(i, crc(x)) for i, x in changed] + [(12, crc(good)^1)])
        send("humidity", 0x90)
        send("humiditylo", 0)
        send("humiditycrc", crc(0x90))
    p.branch("jmp", "idle")
    p.label("auxiliary")
    ack()
    p.label("zeros")
    send("aux", 0)
    p.branch("jmp", "zeros")
    p.label("nack")
    p.emit(op.wait_pin(SCL, 1))
    p.label("done")
    p.emit(op.wait_pin(SCL, 0))
    p.branch("jmp", "idle")
    return p.finish().words


def watcher(driver):
    p = new()
    address, (initial, good, _) = profile(driver)
    p.emit(op.out(0), op.direction(8), op.limit(0))
    for name, want in (("first", initial), ("rest", good)):
        p.label(name)
        p.emit(op.wait_pin(MEASURE, 1), op.wait_pin(SCL, 1), op.wait_pin(SDA, 0), op.wait_pin(SCL, 0))
        receive(p, name+"address")
        eq(p, 2*address+1, name+"ack")
        p.branch("jmp", "alarm")
        p.label(name+"ack")
        p.emit(op.wait_pin(SCL, 1))
        p.branch("jpin", "alarm", SDA, 1)
        p.emit(op.wait_pin(SCL, 0))
        receive(p, name+"high")
        eq(p, want, name+"ok")
        p.branch("jmp", "alarm")
        p.label(name+"ok")
        if driver == "sht4x":
            for suffix, value in (("low", 0), ("crc", crc(want))):
                p.emit(op.wait_pin(SCL, 1), op.wait_pin(SCL, 0))
                receive(p, name+suffix)
                eq(p, value, name+suffix+"ok")
                p.branch("jmp", "alarm")
                p.label(name+suffix+"ok")
        p.branch("jmp", "clear")
    p.label("alarm")
    p.emit(op.out(8), op.wait(7), op.out(0))
    p.label("clear")
    p.emit(op.wait_pin(MEASURE, 0))
    p.branch("jmp", "rest")
    return p.finish().words
