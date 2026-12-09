#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Autonomous immediate-data sequence for the existing byte-ops-v1 engine.

RX retains the committed index. No INPUT instruction modifies RX during a frame.
Each byte chooses immediate TX contents from RX; no data RAM or FIFO is added.
Only the 32-rise deselection path changes RX. >32 rises invalidate the selection.
START enters word zero and resets index; watchdog expiry needs a host START.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from itertools import islice

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.hardware_profile import QUAD, WIDE, ROUTING, SRAM
from tools.protocol_program import (Assembler, BYTE_INSTRUCTION_SET, _integer,
    acc_load, acc_add_rx, rx_from_acc, count, direction, limit, load, out,
    reverse_byte, shift, skip_ne, validate_words, wait_pin)

MAX_FRAMES = 3
HEALTHY_FAULT_RECOVERY = (0x01941400, 0x01951401, 0xff5c1400)


def assembled_program(frames=HEALTHY_FAULT_RECOVERY, policy="hold_last", watchdog=64):
    """Compile 1..3 arbitrary raw words; capacity is a host API bound, not FIFO depth.

    Low-level compatibility API: watchdog defaults to the historical 20 MHz 64 units.
    Use reply_sequence_program() for 20/40 MHz and the Build 7 simulation at 50 MHz.
    Final falling edge is optional; see timing_contract() for qualified timing.
    CS aborts before 32 rises retry; after 32 rises commit. A 33rd rising edge
    invalidates the transaction and holds D0 until CS, then retries the index.
    """
    if policy not in ("hold_last", "cycle"):
        raise ValueError("policy must be hold_last or cycle")
    try:
        frames = list(islice(frames, MAX_FRAMES + 1))
    except TypeError as error:
        raise ValueError("frames must be an iterable") from error
    if not 1 <= len(frames) <= MAX_FRAMES:
        raise ValueError("host sequence must contain one through three frames")
    frames = [_integer(v, 0, 0xffffffff, "raw frame") for v in frames]
    watchdog = _integer(watchdog, 1, 4095, "watchdog units")
    p = Assembler(ROUTING, instruction_set=BYTE_INSTRUCTION_SET)
    p.label("restart")
    p.emit(acc_load(0), rx_from_acc())
    p.label("release")
    p.emit(direction(0), out(0), limit(0))
    p.label("wait_deselected")
    p.emit(wait_pin(2, 1))
    p.label("wait_selected")
    p.emit(wait_pin(2, 0))
    p.label("selected_limit")
    p.emit(limit(watchdog), direction(1))

    def level_loop(label, level, matched):
        p.label(label)
        p.label("check_cs_" + label)
        p.branch("jpin", "release", 2, 1)
        p.branch("jpin", matched, 1, level)
        p.branch("jmp", label)

    for b in range(4):
        values = [reverse_byte((word >> (24 - b * 8)) & 255) for word in frames]
        default = max(dict.fromkeys(values), key=values.count)
        p.label(f"byte{b}_load")
        p.emit(load(default))
        for index, value in enumerate(values):
            if value != default:
                p.emit(skip_ne(index), load(value))
        # Last bit gets its own high/low tail so CS may rise without final fall.
        p.emit(count(7 if b == 3 else 8))
        p.label(f"byte{b}_bit")
        p.label(f"check_cs_byte{b}_bit")
        p.branch("jpin", "release", 2, 1)
        p.emit(shift(0))
        level_loop(f"byte{b}_high", 1, f"byte{b}_low")
        level_loop(f"byte{b}_low", 0, f"byte{b}_count")
        p.label(f"byte{b}_count")
        p.branch("loop", f"byte{b}_bit")
    p.label("last_bit")
    p.branch("jpin", "release", 2, 1)
    p.emit(shift(0))
    level_loop("last_high", 1, "thirty_two_high")
    p.label("thirty_two_high")
    p.branch("jpin", "commit", 2, 1)
    p.branch("jpin", "thirty_two_low", 1, 0)
    p.branch("jmp", "thirty_two_high")
    p.label("thirty_two_low")
    p.branch("jpin", "commit", 2, 1)
    p.branch("jpin", "extra_clock", 1, 1)
    p.branch("jmp", "thirty_two_low")
    p.label("extra_clock")
    p.emit(wait_pin(2, 1))
    p.branch("jmp", "release")
    p.label("commit")
    p.emit(direction(0), out(0), limit(0))
    p.emit(skip_ne(len(frames) - 1))
    p.branch("jmp", "exhausted")
    p.emit(acc_load(1), acc_add_rx(), rx_from_acc())
    p.branch("jmp", "wait_deselected")
    p.label("exhausted")
    if policy == "cycle":
        p.emit(acc_load(0), rx_from_acc())
    p.branch("jmp", "wait_deselected")
    return p.finish()


DEFAULT_CLOCK_MHZ = 40
CLOCKS = (20, 40, 50)


def timing_contract(clock_mhz=DEFAULT_CLOCK_MHZ):
    """Return the bounded mode-0 contract; this does not configure a clock.

    SCLK must be low at selection. All selected intervals, including stalls,
    count toward maximum_cs_low_ns. A pull-up makes a fully undriven read all
    ones, but cannot flag every mid-frame release after the fault bit was sent.
    """
    if type(clock_mhz) is not int or clock_mhz not in CLOCKS:
        raise ValueError("clock_mhz must be 20, 40 or 50")
    period = 1000 // clock_mhz
    return dict(clock_mhz=clock_mhz, frequency_hz=clock_mhz*1_000_000,
                clock_period_ns=period, minimum_spi_half_clocks=64 * clock_mhz // 20,
                minimum_cs_setup_clocks=64 * clock_mhz // 20, minimum_final_rise_hold_clocks=64 * clock_mhz // 20,
                minimum_cs_high_clocks=64 * clock_mhz // 20, minimum_spi_half_ns=3200,
                spi_mode=0, sclk_idle_level=0,
                maximum_spi_half_clocks=240 * clock_mhz // 20, maximum_spi_half_ns=12000,
                maximum_cs_setup_clocks=240 * clock_mhz // 20, maximum_cs_setup_ns=12000,
                maximum_final_rise_hold_clocks=240 * clock_mhz // 20, maximum_final_rise_hold_ns=12000,
                maximum_cs_low_clocks=16000 * clock_mhz // 20, maximum_cs_low_ns=800000,
                watchdog_units=64 * clock_mhz // 20, watchdog_ns=819200,
                undriven_so_bias="pull-up required; fixture models undriven SO as 1",
                undriven_so_limit="not universal detection of arbitrary mid-frame release",
                host_control_during_selection="forbidden; discard interrupted reads",
                maximum_output_release_clocks=16, maximum_output_release_ns=16*period,
                peer_uart_period_clocks=128 * clock_mhz // 20, peer_uart_period_ns=6400)


def reply_sequence_program(frames=HEALTHY_FAULT_RECOVERY, policy="hold_last", *,
                           clock_mhz=DEFAULT_CLOCK_MHZ):
    """Return a validated Program for 1..3 autonomous replies, default 40 MHz.

    SO/SCLK/CS are logical pins 0/1/2; reserve only SO. Configure routing and
    the actual core clock separately. A verified upload should leave the engine
    stopped until the caller starts it. Imports and generation perform no I/O.
    """
    selected = timing_contract(clock_mhz)
    return assembled_program(frames, policy, selected["watchdog_units"])


def image(frames=HEALTHY_FAULT_RECOVERY, policy="hold_last", *, clock_mhz=DEFAULT_CLOCK_MHZ,
          hardware_profile=ROUTING):
    """Return a portable JSON-compatible image with ISA, clock and policy metadata."""
    try:
        frames = list(islice(frames, MAX_FRAMES+1))
    except TypeError as error:
        raise ValueError("frames must be an iterable") from error
    if hardware_profile not in (ROUTING, SRAM, QUAD, WIDE):
        raise ValueError("reply sequence requires a configurable-pin hardware profile")
    program = reply_sequence_program(frames, policy, clock_mhz=clock_mhz)
    validate_words(program.words, hardware_profile, labels=program.labels,
                   instruction_set=program.instruction_set)
    encoded = b"".join(word.to_bytes(2,"little") for word in program.words)
    return dict(schema="buscraft-max31855-reply-sequence-v1", hardware_profile=hardware_profile,
                instruction_set=program.instruction_set, clock=timing_contract(clock_mhz),
                policy=policy, frames=[f"{value:08x}" for value in frames],
                logical_pins=dict(so=0,sclk=1,cs=2), writable_mask=1,
                words=program.words, word_count=len(program.words), labels=program.labels,
                image_encoding="uint16-little-endian", image_sha256=hashlib.sha256(encoded).hexdigest(),
                host_sequence_limit=MAX_FRAMES,
                completion="exactly 32 rising clocks followed by CS deselection",
                partial_or_extra_clocks="retry current frame", watchdog_recovery="host START resets to frame 0")


def _raw_word(text):
    if not re.fullmatch(r"(?:0[xX])?[0-9a-fA-F]{8}", text):
        raise argparse.ArgumentTypeError("each frame must have eight hexadecimal digits, optionally prefixed 0x")
    return int(text,16)


def main(argv=None):
    parser=argparse.ArgumentParser(description="Generate autonomous MAX31855 firmware; hardware is not accessed.")
    parser.add_argument("frames",nargs="*",type=_raw_word,help="one through three raw 32-bit hex frames; default healthy/fault/recovery")
    parser.add_argument("--policy",choices=("hold_last","cycle"),default="hold_last")
    parser.add_argument("--clock-mhz",type=int,choices=CLOCKS,default=DEFAULT_CLOCK_MHZ)
    parser.add_argument("--hardware-profile", choices=(ROUTING, SRAM, QUAD, WIDE), default=ROUTING)
    parser.add_argument("--format",choices=("hex","json"),default="hex")
    parser.add_argument("--output",type=Path,help="new output file (existing files are refused); default stdout")
    args=parser.parse_args(argv)
    try:
        result=image(args.frames or HEALTHY_FAULT_RECOVERY,args.policy,clock_mhz=args.clock_mhz,
                     hardware_profile=args.hardware_profile)
        payload=(json.dumps(result,indent=2,sort_keys=True)+"\n" if args.format=="json" else
                 "".join(f"{word:04x}\n" for word in result["words"]))
        if args.output is None:
            sys.stdout.write(payload)
        else:
            with args.output.open("x") as handle:handle.write(payload)
    except (ValueError,OSError) as error:
        parser.error(str(error))
    return 0


if __name__=="__main__":raise SystemExit(main())
