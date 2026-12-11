"""Assemble the pin-driven DCF77 receiver for the trial's accelerated waveform."""
from report import report_tx
from tools import protocol_program as p


def assemble():
    asm = p.Assembler(profile="flex-quad-wide-v1", instruction_set="word16-v1")
    emit, label = asm.emit, asm.label
    index, pulse, parity, minute = range(4)
    priming = 255

    def jump(target):
        asm.branch("jmp", target)

    def pin(level, target):
        asm.branch("jpin", target, pin=0, level=level)

    def equal(value, target):
        emit(p.skip_ne(value))
        jump(target)

    def require(value, name):
        equal(value, name)
        jump("recover")
        label(name)

    def guard(name, count, unexpected, failure="recover"):
        emit(p.count(count))
        label(name)
        pin(unexpected, failure)
        asm.branch("loop", name)

    def poll(name, count, level, target):
        guard(name, count, level, target)
        jump("recover")

    emit(p.set_pin(3, 1), p.direction(8))
    jump("arm")

    # A 1,200-clock low stretch exceeds either kind of in-frame low gap.
    label("recover")
    emit(p.wait_pin(0, 0))
    for part in range(3):
        guard(f"quiet_{part}", 200, 1)

    label("arm")
    emit(p.acc_load(priming), p.rx_from_acc(), p.data_store(index))
    emit(p.wait_pin(0, 0), p.wait_pin(0, 1))

    label("receive")
    # Relative to the observed rise, accept falls near cycle 50 or 100.
    guard("initial_high", 18, 0)
    guard("short_fall", 15, 0, "short")
    guard("extended_high", 9, 0)
    poll("long_fall", 15, 0, "long")

    label("short")
    guard("short_low", 25, 1)
    emit(p.acc_load(0))
    jump("classify")

    label("long")
    emit(p.acc_load(1))
    label("classify")
    emit(p.rx_from_acc(), p.data_store(pulse), p.data_load(index))
    equal(priming, "prime")
    equal(59, "close")
    equal(18, "control_one")
    equal(20, "control_one")
    # For the remaining control bits the high bit of index + 107 is clear.
    emit(p.acc_load(107), p.acc_add_rx())
    emit(*(p.crc_lsb(0) for _ in range(7)), p.rx_from_acc())
    equal(0, "control_zero")

    # Toggle the accumulated group parity only for a received one.
    emit(p.data_load(pulse))
    equal(0, "dispatch_data")
    emit(p.data_load(parity), p.acc_load(1), p.acc_xor_rx())
    emit(p.rx_from_acc(), p.data_store(parity))

    label("dispatch_data")
    emit(p.data_load(index))
    for bit in (28, 35, 58):
        equal(bit, "parity_end")
    weights = (1, 2, 4, 8, 10, 20, 40)
    for offset in range(len(weights)):
        equal(21 + offset, f"minute_{offset}")
    jump("advance")

    for offset, weight in enumerate(weights):
        label(f"minute_{offset}")
        emit(p.data_load(pulse))
        target = "check_units" if offset == 3 else "advance"
        equal(0, target)
        emit(p.data_load(minute), p.acc_load(weight), p.acc_add_rx())
        emit(p.rx_from_acc(), p.data_store(minute))
        jump(target)

    label("check_units")
    emit(p.data_load(minute))
    for invalid in range(10, 16):
        equal(invalid, "recover")
    jump("advance")

    label("parity_end")
    emit(p.data_load(parity))
    require(0, "parity_even")
    emit(p.data_load(index))
    equal(28, "check_minute_range")
    jump("advance")

    label("check_minute_range")
    # The sum is at most 79 here. Adding 68 sets bit 7 exactly for 60+.
    emit(p.data_load(minute), p.acc_load(68), p.acc_add_rx())
    emit(*(p.crc_lsb(0) for _ in range(7)), p.rx_from_acc())
    require(0, "minute_in_range")
    jump("advance")

    label("control_zero")
    emit(p.data_load(pulse))
    require(0, "control_zero_ok")
    jump("advance")

    label("control_one")
    emit(p.data_load(pulse))
    require(1, "control_one_ok")
    jump("advance")

    label("prime")
    emit(p.data_load(pulse))
    require(0, "prime_ok")
    emit(p.data_store(parity), p.data_store(minute))
    jump("advance")

    label("close")
    emit(p.data_load(pulse))
    require(0, "close_ok")
    emit(p.data_load(minute), p.copy_rx())
    report_tx(asm)
    jump("recover")

    label("advance")
    emit(p.data_load(index), p.acc_load(1), p.acc_add_rx())
    emit(p.rx_from_acc(), p.data_store(index))
    equal(0, "marker_gap")
    equal(59, "marker_gap")
    jump("ordinary_gap")

    label("marker_gap")
    guard("missing_second", 250, 1)
    label("ordinary_gap")
    # Early and late limits leave margin for dispatch and shared SRAM latency.
    guard("inter_pulse_low", 146, 1)
    poll("rise_window", 90, 1, "receive")

    return asm.finish().words
