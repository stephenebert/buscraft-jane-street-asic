# SPDX-License-Identifier: Apache-2.0
"""40 MHz Buscraft HX711 wire programs. P0=PD_SCK, P1=DOUT, P2=reader UART."""

import argparse
from pathlib import Path

from tools.protocol_program import (
    Assembler,
    copy_rx,
    count,
    direction,
    in_bit,
    load,
    out,
    reverse_byte,
    set_pin,
    shift,
    wait,
    wait_pin,
)

CLOCK, DATA, UART = 0, 1, 2
UART_PERIOD = 347
SCRIPT = (0xAAAAAA, 0x555555, 0x8123E7)


def reader_program(pulses=25):
    """Read 24 bits, select the next gain and transmit three MSB-first UART bytes."""
    if type(pulses) is not int or pulses not in (25, 26, 27):
        raise ValueError("HX711 requires 25, 26 or 27 clocks")
    p = Assembler("flex-v3")
    p.emit(out(1 << UART), direction((1 << UART) | (1 << CLOCK)))
    p.label("await_conversion")
    p.emit(wait_pin(DATA, 0), wait(8))
    for i in range(3):
        p.emit(count(8))
        bit = f"sample_{i}"
        p.label(bit)
        p.emit(set_pin(CLOCK, 1), wait(37), in_bit(DATA), set_pin(CLOCK, 0), wait(37))
        p.branch("loop", bit)
        if i == 2:
            p.emit(count(pulses - 24))
            p.label("gain_select")
            p.emit(set_pin(CLOCK, 1), wait(38), set_pin(CLOCK, 0), wait(37))
            p.branch("loop", "gain_select")
            p.emit(wait_pin(DATA, 1))
        p.emit(copy_rx(), count(8), set_pin(UART, 0), wait(UART_PERIOD - 2))
        serial = f"uart_{i}"
        p.label(serial)
        p.emit(shift(UART), wait(UART_PERIOD - 3))
        p.branch("loop", serial)
        p.emit(set_pin(UART, 1), wait(UART_PERIOD - 2))
    p.branch("jmp", "await_conversion")
    return p.finish().words


def _busy(p, label, fast, channel=False):
    if fast:
        p.emit(wait(690 if channel else 8))
    else:
        p.emit(count(125))
        p.label(label)
        # 125 x 4000 clocks is 12.5 ms. The channel decoder spends approximately
        # 510 additional clocks polling for trailing pulses before entering here.
        p.emit(wait(3994 if channel else 3998))
        p.branch("loop", label)
    p.emit(set_pin(DATA, 0))


def _respond(p, patches, *, prepared, delayed, busy=False):
    if prepared:
        # Structurally validate the entire image using a known one-word placeholder
        # first. Only these saved addresses receive the experimental instruction.
        patches.append(len(p.words))
        p.emit(wait_pin(CLOCK, 1))
    else:
        p.emit(wait_pin(CLOCK, 1))
        if delayed:
            p.emit(wait(2))
        p.emit(set_pin(DATA, 1) if busy else shift(DATA))
    p.emit(wait_pin(CLOCK, 0))


def _data(p, prefix, value, patches, *, prepared, delayed=False, early=False):
    if type(value) is not int or not 0 <= value <= 0xFFFFFF:
        raise ValueError("sample must be a 24-bit unsigned wire value")
    for byte in range(3):
        p.emit(load(reverse_byte((value >> (8 * (2 - byte))) & 255)))
        remaining = 8
        if early and byte == 0:
            # Preserve the ready indication and the first bit. Subsequent output
            # anticipates the next clock while SCK is still low (negative control).
            _respond(p, patches, prepared=False, delayed=False)
            remaining = 7
        p.emit(count(remaining))
        bit = f"{prefix}_bit_{byte}"
        p.label(bit)
        if early:
            p.emit(shift(DATA), wait_pin(CLOCK, 1), wait_pin(CLOCK, 0))
        else:
            _respond(p, patches, prepared=prepared, delayed=delayed)
        p.branch("loop", bit)


def _dout_busy(p, patches, prepared):
    if prepared:
        p.emit(load(1))
    _respond(p, patches, prepared=prepared, delayed=False, busy=True)


def _finish(p, patches):
    words = p.finish().words
    if patches:
        from experiments.prepared_bit.candidate import edge_shift

        # Only the experimental RTL implements these encodings.
        for address in patches:
            words[address] = edge_shift(CLOCK, 1, DATA)
    return words


def scripted_target(samples=SCRIPT, *, fast=False, prepared=False, delayed=False, early=False):
    """Repeat 25-clock A/128 frames. fast shortens only the conversion interval."""
    samples = tuple(samples)
    if not samples or (early or delayed) and prepared:
        raise ValueError("supply samples and choose one target implementation")
    p = Assembler("flex-v3")
    patches = []
    p.emit(out(1 << DATA), direction(1 << DATA))
    p.label("cycle")
    for frame, value in enumerate(samples):
        _busy(p, f"conversion_{frame}", fast)
        _data(p, f"frame_{frame}", value, patches, prepared=prepared, delayed=delayed, early=early)
        _dout_busy(p, patches, prepared)
    p.branch("jmp", "cycle")
    return _finish(p, patches)


def channel_target(a128=0x123456, b32=0xE1C387, a64=0x5321C7, *, fast=False, prepared=False):
    """Serve programmed raw values; pulse count selects the next conversion."""
    p = Assembler("flex-v3")
    patches = []
    p.emit(out(1 << DATA), direction(1 << DATA))
    for label, value in (("a128", a128), ("b32", b32), ("a64", a64)):
        p.label(label)
        _busy(p, f"conversion_{label}", fast, channel=True)
        _data(p, label, value, patches, prepared=prepared)
        p.branch("jmp", "tail")
    p.label("tail")
    _dout_busy(p, patches, prepared)
    for edge, following, default in (
        ("extra_26", "pulse_26", "a128"),
        ("extra_27", "pulse_27", "b32"),
    ):
        p.emit(count(255))
        p.label(edge)
        p.branch("jpin", following, CLOCK, 1)
        p.branch("loop", edge)
        p.branch("jmp", default)
        p.label(following)
        p.emit(wait_pin(CLOCK, 0))
    p.branch("jmp", "a64")
    return _finish(p, patches)


def write_hex(path, words):
    Path(path).write_text("".join(f"{word:04x}\n" for word in words))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("reader", "target", "channel"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--pulses", type=int, default=25)
    parser.add_argument("--one-frame", action="store_true")
    parser.add_argument("--fast", action="store_true")
    parser.add_argument("--prepared", action="store_true")
    args = parser.parse_args()
    if args.role == "reader":
        image = reader_program(args.pulses)
    elif args.role == "channel":
        image = channel_target(fast=args.fast, prepared=args.prepared)
    else:
        image = scripted_target(
            SCRIPT[:1] if args.one_frame else SCRIPT, fast=args.fast, prepared=args.prepared
        )
    write_hex(args.output, image)
    print(f"{len(image)} words")
