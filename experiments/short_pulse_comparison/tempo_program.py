# SPDX-License-Identifier: Apache-2.0
"""Tempo candidate for the declared short-pulse wire-level comparison.

``firmware(delay_us, width_us, source_root)`` returns JSON-serializable public
loader inputs. ``engines`` is ordered [UART engine 0, pulse engine 1]; each
engine supplies 24-bit words and page-relative ``register_writes``. Load both
while stopped, then issue the top-level ``arm`` global-register write. The
format is compatible with experiments.robust_trigger.native_bench.Ports.load;
that older fixture's fixed pin wiring must NOT be reused for these mappings.

This is a new candidate program for unchanged, pinned Tempo RTL/assembler.
Its parser adapts our retained one-engine feasibility candidate. The upstream
ISA, assembler and original project belong to satyaammu93/jane-street-asic-2026
at revision 65e0a742c1f91ac730c137afea5e154287267d67, with its retained LICENSE.
The source root may name protocol_emulator itself or its containing directory.

Both engines use the native 50 MHz external clock with divider 1 (40 ns ticks).
Engine 1 watches SDA6/SCL4; only pin 1 is writable. It recognizes the fixed
0x20 write, pointer 0x0e, repeated START, 0x20 read and final address ACK.
Delay is additional instruction time after that ACK recognition. Pulse width
is exactly the requested number of ticks, including the high SET instruction.
This does not claim arbitrary partial-transfer recovery or measured behavior.
Engine 0 drives only pin 3, repeating eleven UART bytes without host/FIFO service.
"""
from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation
import hashlib
import importlib.util
import json
from pathlib import Path
import sys


REVISION = "65e0a742c1f91ac730c137afea5e154287267d67"
ASSEMBLER_SHA256 = "891669d61c6743cfeca2c1154cecccf9a19e3f9a961a522c6a95b317a77c4242"
CLOCK_HZ = 50_000_000
DIVIDER = 1
TICK_PS = 40_000
UART_BIT_TICKS = 160
UART_PAYLOAD = b"IRQ READY\r\n"
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = ROOT / "build/competitor-feasibility-01/tempo/protocol_emulator"


def _assembler(source_root):
    root = Path(source_root)
    path = root / "software/assembler.py"
    if not path.is_file():
        path = root / "protocol_emulator/software/assembler.py"
    if hashlib.sha256(path.read_bytes()).hexdigest() != ASSEMBLER_SHA256:
        raise ValueError("Tempo assembler does not match the pinned source")
    name = "short_pulse_comparison_pinned_tempo_assembler"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ValueError("Cannot load pinned Tempo assembler")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _ticks(microseconds, name):
    if isinstance(microseconds, bool) or not isinstance(microseconds, (int, float, str)):
        raise ValueError(name + " must be a number or decimal string")
    try:
        value = Decimal(str(microseconds)) * 25
    except InvalidOperation as error:
        raise ValueError(name + " must be decimal microseconds") from error
    if not value.is_finite() or value != value.to_integral_value() or not 1 <= value <= 50000:
        raise ValueError(name + " must be 0.04..2000 us in exact 0.04 us steps")
    return int(value)


def _delay(ticks, prefix):
    """Elapsed instruction ticks until the following instruction executes.

    SET X has 1+r ticks; JMP XNZ executes q times, each taking 256 ticks,
    including its final not-taken branch. Thus total is 1+r+q*256, with
    q,r = divmod(ticks-1,256). No loop count is silently truncated.
    """
    if type(ticks) is not int or not 0 <= ticks <= 50000:
        raise ValueError("unsupported delay tick count")
    if ticks == 0:
        return []
    if ticks <= 256:
        return [f"NOP @ {ticks - 1}"]
    q, r = divmod(ticks - 1, 256)
    return [f"SET x, {q - 1} @ {r}", f"{prefix}:", f"JMP xnz, {prefix} @ 255"]


def _trigger_source(delay_ticks, width_ticks):
    lines = [
        "# Engine 1: fixed first-INTFA-read pulse; physical SDA6/SCL4/event1.",
        "SET pins, 0", "SET dirs, 2",
    ]

    def start(label):
        lines.extend([label + ":", "WAIT high6", "WAIT high4", "WAIT low6",
                      "IN right4, 1", "ALU and, 128", "JMP zero, reject", "WAIT low4"])

    def receive(label, value):
        lines.extend(["SET x, 7", label + ":", "WAIT high4", "IN left6",
                      "WAIT low4", f"JMP xnz, {label}", f"ALU xor, {value}",
                      "JMP nonzero, reject", "WAIT high4", "IN right6, 1",
                      "ALU and, 128", "JMP nonzero, reject", "WAIT low4"])

    start("search")
    receive("write_address_bits", 0x40)
    receive("pointer_bits", 0x0e)
    start("repeated_start")
    receive("read_address_bits", 0x41)
    lines += ["pulse_delay:"] + _delay(delay_ticks, "delay_loop")
    lines += ["pulse_high:", "SET setpins, 2"]
    # The high SET itself consumes one tick before the following instruction.
    lines += _delay(width_ticks - 1, "width_loop")
    lines += ["pulse_low:", "SET clearpins, 2", "park:", "JMP always, park",
              "reject:", "JMP always, search"]
    return "\n".join(lines) + "\n"


def _uart_source():
    lines = ["# Engine 0: autonomous eleven-byte 8N1 loop on physical pin3.",
             "SET pins, 8", "SET dirs, 8", "JMP always, dispatch_0",
             "transmit:", "SET x, 7", "frame_start:", "SET clearpins, 8 @ 159",
             "data_bits:", "OUT lsb3 @ 158", "JMP xnz, data_bits",
             "frame_stop:", "SET setpins, 8 @ 143", "JMP always, dispatch_0"]
    for index, byte in enumerate(UART_PAYLOAD):
        last = index == len(UART_PAYLOAD) - 1
        lines += [f"dispatch_{index}:",
                  f"JMP ynz, dispatch_{0 if last else index + 1}",
                  # The dispatch visits index+1 branches. Compensate with a
                  # shorter SET delay for later bytes, keeping stop-to-start
                  # exactly 144+1+(index+1)+(11-index)+1+1+1 = 160 ticks.
                  f"SET sr, {byte} @ {10 - index}",
                  f"SET y, {0 if last else index + 1}", "JMP always, transmit"]
    return "\n".join(lines) + "\n"


def firmware(delay_us, width_us, source_root=DEFAULT_SOURCE):
    """Compile timing parameters only; never accept case/driver outcomes.

    Supported values are 0.04..2000 us in exact 0.04 us increments. This
    comparator's 40 ns resolution differs from flex-v3's 50 ns resolution;
    all frozen 10/1300 us delays and 1500/1800 us widths are exactly supported.
    No measured qualification or general hardware superiority is implied.
    """
    delay_ticks, width_ticks = _ticks(delay_us, "delay_us"), _ticks(width_us, "width_us")
    assembler = _assembler(source_root)
    engines = []
    for index, (source, ownership) in enumerate(((_uart_source(), 8),
                                                (_trigger_source(delay_ticks, width_ticks), 2))):
        program = assembler.assemble(source)
        words = list(program.words)
        engines.append(dict(engine=index, words=words, word_count=len(words),
            bits_per_word=24, instruction_bits=24*len(words), source=source,
            labels=program.labels, ownership_mask=ownership, open_drain_mask=0,
            divider=DIVIDER, timeout=0,
            register_writes=[[8, ownership], [9, 0], [10, DIVIDER], [11, 0], [12, 0], [13, 0]],
            words_sha256=hashlib.sha256(b"".join(w.to_bytes(3, "big") for w in words)).hexdigest()))
    return dict(schema="short-pulse-comparison-tempo-firmware-v1",
        upstream_revision=REVISION, assembler_sha256=ASSEMBLER_SHA256,
        clock_hz=CLOCK_HZ, bits_per_word=24, engines=engines,
        total_words=sum(e["word_count"] for e in engines),
        total_instruction_bits=sum(e["instruction_bits"] for e in engines),
        arm=dict(address=0x7e, value=0xf3),
        timing=dict(engine_tick_ps=TICK_PS, delay_ticks=delay_ticks, pulse_width_ticks=width_ticks,
                    delay_ps=delay_ticks*TICK_PS, pulse_width_ps=width_ticks*TICK_PS,
                    delay_origin="first instruction tick after final address-ACK WAIT succeeds",
                    uart_bit_ticks=UART_BIT_TICKS, uart_bit_period_ps=UART_BIT_TICKS*TICK_PS,
                    uart_payload_hex=UART_PAYLOAD.hex()),
        pins=dict(sda=6, scl=4, event=1, irq=7, uart=3),
        scope="Fixed first read prefix, one pulse, autonomous UART; no claim of arbitrary partial-transfer recovery or measured qualification.")


build = firmware


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delay-us", required=True)
    parser.add_argument("--width-us", required=True)
    parser.add_argument("--source-root", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    program = firmware(args.delay_us, args.width_us, args.source_root)
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "firmware.json").write_text(json.dumps(program, indent=2) + "\n")
    for engine in program["engines"]:
        stem = args.output / ("engine-" + str(engine["engine"]))
        stem.with_suffix(".asm").write_text(engine["source"])
        stem.with_suffix(".hex").write_text("".join(f"{word:06x}\n" for word in engine["words"]))


if __name__ == "__main__":
    main()
