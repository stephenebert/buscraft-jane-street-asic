# SPDX-License-Identifier: Apache-2.0
"""Capable Tempo firmware for the bounded pre-initialization pulse comparison.

The earlier short_pulse_comparison generator remains unchanged. This version
shares a byte receiver across write address, pointer and read address, freeing
space for explicit address-only STOP recovery. It reuses the identical
autonomous UART image and the upstream hash-pinned assembler.

firmware(delay_us, width_us, source_root, output_mode="pulse") returns the same
JSON/public-loader interface as short_pulse_comparison. output_mode="none"
parks after recognition without generating an event, as a firmware control.
Neither generator accepts the actual prefix, predicted outcome or driver.

Native Tempo revision65e0a742c1f91ac730c137afea5e154287267d67 is attributed to
satyaammu93/jane-street-asic-2026; its unchanged Apache-2.0 source and assembler
license are retained separately. This candidate is not an architectural
minimum, a general I2C monitor, or a measured qualification result.
"""
from __future__ import annotations

import hashlib

from experiments.short_pulse_comparison import tempo_program as original


def _source(delay_ticks, width_ticks, output_mode):
    # Y=0: write address; Y=1: pointer; Y=2: read address.
    # A successful comparison restores the next explicit phase. The pointer
    # MSB is necessarily zero for fixed register0x0e. Its high phase must not
    # be mistaken for a data bit when it is actually an address-only STOP.
    lines = [
        "# Engine1: bounded recoverable0x20/0x0e/0x20-read pulse.",
        "SET pins, 0", "SET dirs, 2",
        "search:", "SET y, 0",
        "start:", "WAIT high6", "WAIT high4",
        # SDA can rise during an ACK's low clock, then fall before the STOP's
        # high clock. Qualify both idle levels before looking for START.
        "IN right6, 1", "ALU and, 128", "JMP zero, start", "WAIT low6",
        "IN right4, 1", "ALU and, 128", "JMP zero, search", "WAIT low4",
        "SET x, 7",
        "bits:", "WAIT high4", "IN left6", "WAIT low4", "JMP xnz, bits",
        "compare:", "JMP yzero, write_compare",
        "JMP ynz, compare_tail",
        "compare_tail:", "JMP yzero, pointer_compare",
        "read_compare:", "ALU xor, 65", "JMP nonzero, search", "SET y, 3",
        "JMP always, ack",
        "pointer_compare:", "ALU xor, 14", "JMP nonzero, search", "SET y, 2",
        "JMP always, ack",
        "write_compare:", "ALU xor, 64", "JMP nonzero, search", "SET y, 1",
        "ack:", "WAIT high4", "IN right6, 1", "ALU and, 128",
        "JMP nonzero, search", "WAIT low4",
        "ALU from_y", "ALU xor, 1", "JMP zero, pointer",
        "ALU xor, 3", "JMP zero, start",
        "pulse_delay:",
    ]
    lines += original._delay(delay_ticks, "delay_loop")
    if output_mode == "pulse":
        lines += ["pulse_high:", "SET setpins, 2"]
        lines += original._delay(width_ticks - 1, "width_loop")
        lines += ["pulse_low:", "SET clearpins, 2"]
    lines += [
        "park:", "JMP always, park",
        "pointer:", "WAIT high4", "SET sr, 0", "IN left6", "JMP nonzero, search",
        "pointer_zero:", "IN right4, 1", "ALU and, 128",
        "JMP zero, pointer_tail",
        "IN right6, 1", "ALU and, 128", "JMP zero, pointer_zero",
        # SDA may have risen after SCL fell between the preceding two tests.
        # Check SCL again before calling that transition a STOP.
        "IN right4, 1", "ALU and, 128", "JMP nonzero, search",
        "pointer_tail:", "SET sr, 0", "SET x, 6", "JMP always, bits",
    ]
    return "\n".join(lines) + "\n"


def firmware(delay_us, width_us, source_root=original.DEFAULT_SOURCE, output_mode="pulse"):
    """Compile timing only; physical SDA6/SCL4/event1/IRQ7 and UART3 remain fixed."""
    if output_mode not in ("pulse", "none"):
        raise ValueError("output_mode must be pulse or none")
    result = original.firmware(delay_us, width_us, source_root)
    timing = result["timing"]
    source = _source(timing["delay_ticks"], timing["pulse_width_ticks"], output_mode)
    assembled = original._assembler(source_root).assemble(source)
    words = list(assembled.words)
    trigger = result["engines"][1]
    trigger.update(words=words, word_count=len(words), instruction_bits=len(words)*24,
                   source=source, labels=assembled.labels,
                   words_sha256=hashlib.sha256(b"".join(w.to_bytes(3, "big") for w in words)).hexdigest())
    result.update(schema="preinit-pulse-tempo-firmware-v2",
        output_mode=output_mode,
        total_words=sum(engine["word_count"] for engine in result["engines"]),
        total_instruction_bits=sum(engine["instruction_bits"] for engine in result["engines"]),
        scope="One fixed-register pulse after bounded initialization and declared recovery prefixes; shared receiver, native unchanged RTL, autonomous UART. No arbitrary mid-byte abort guarantee.")
    return result


build = firmware
