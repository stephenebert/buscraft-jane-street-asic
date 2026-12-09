# SPDX-License-Identifier: Apache-2.0
"""Two capable, bounded ACK-target programs for unchanged pinned Tempo RTL.

``firmware(kind, source_root)`` supplies public loader inputs for ``per_wait``
and ``deadline``. Both receive three bytes on SDA6/SCL4 and await one four-byte
approval packet before acknowledging each byte. Packet contents are arbitrary;
the packet's completion means approval. Engine 0 continuously transmits 0x55,
8N1 at 6.4 us/bit on pin 3. Received bytes remain in engine 1's RX FIFO.

The total-deadline candidate uses a disclosed UO5 -> UIO0 jumper. UO5 means TX
space, not TX data: its low state proves that all four FIFO slots are occupied,
so the subsequent four PULLs cannot block. While a partial packet is present,
the target polls the deadline event. The host address must remain on engine 1;
the global arm alias 0xfe selects that page too.

The UART engine doubles as a 16 ms timer without changing any UART bit period.
EVENT0 is the active-transaction level; the first hold sets it and subsequent
holds do not restart the timer. EVENT1 requests release. Completion or expiry
clears EVENT0; the UART continues, cancels any unfinished timer, and accepts a
later transaction. Explicit engine-1 restart flushes FIFOs and clears events.
There must be at least 25.6 us from initialization to the next first hold; an
ordinary 100 kHz eight-bit address transfer provides considerably more time.

This is a fixed three-byte transport experiment, not a general I2C slave. The
independent I2C controller must continue its normal clocks when SCL is released.
Native WAIT instructions are not preemptible, so a controller that itself
freezes a clock level indefinitely is outside this experiment's contract.

ISA and assembler: satyaammu93/jane-street-asic-2026 revision
65e0a742c1f91ac730c137afea5e154287267d67 (retained Apache-2.0 license).
No measured qualification or resource minimality is implied by compilation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from experiments.short_pulse_comparison import tempo_program as original


DEFAULT_SOURCE = original.DEFAULT_SOURCE
DEADLINE_US = 16000
UART_DIVIDER = 1
UART_TICK_PS = 40000
UART_BIT_TICKS = 160
PER_WAIT_DIVIDER = 12
PER_WAIT_TIMEOUT = 61539  # ceil(16 ms / 260 ns): 16.00014 ms
APPROVAL_PACKET = bytes([0xac, 0xac, 0xac, 0xac])


def _uart_source(timer: bool) -> str:
    lines = ["SET pins, 8", "SET dirs, 8"]
    if not timer:
        # 0x55 8N1 is five low/high pairs, hence this square wave is an
        # uninterrupted stream of that byte once aligned to its first low.
        lines += ["uart_low:", "SET clearpins, 8 @ 159",
                  "SET setpins, 8 @ 158", "JMP always, uart_low"]
        return "\n".join(lines) + "\n"

    # Every low half is 160 ticks. All paths from a high SET to the following
    # low SET also total 160 ticks; timer events cannot change the UART waveform.
    # Counter values 249 and 4 give 250*5 full pairs = 16 ms. Sampling EVENT0
    # once per pair adds up to 12.8 us to the physical hold-to-expiry delay.
    lines += [
        "idle_low:", "SET clearpins, 8 @ 159",
        "SET setpins, 8 @ 155",  # 156 + branch + (2+1 or 1+1+1)
        "JMP event0, start_timer", "NOP @ 1", "JMP always, idle_low",
        "start_timer:", "SET x, 249", "SET y, 4", "JMP always, active_low",
        "active_low:", "SET clearpins, 8 @ 159",
        "SET setpins, 8 @ 154",  # 155 + one of the five-tick paths below
        "JMP event0, count_pair", "NOP @ 2", "JMP always, idle_low",
        "count_pair:", "JMP xnz, more_pairs", "JMP ynz, next_block",
        "EVENT set1", "JMP always, expired_low",
        "more_pairs:", "NOP @ 1", "JMP always, active_low",
        "next_block:", "SET x, 249", "JMP always, active_low",
        "expired_low:", "SET clearpins, 8 @ 159",
        "SET setpins, 8 @ 156",  # 157 + branch + clear/nop + jump
        "JMP event0, still_expired", "EVENT clear1", "JMP always, idle_low",
        "still_expired:", "NOP", "JMP always, expired_low",
    ]
    return "\n".join(lines) + "\n"


def _target_source(timer: bool) -> str:
    lines = ["EVENT clear0", "EVENT clear1", "SET pins, 80", "SET dirs, 80",
             "SET y, 2", "WAIT high6", "WAIT high4", "WAIT low6", "WAIT low4",
             "receive_byte:", "SET x, 7", "receive_bit:"]

    def deadline_check():
        if timer:
            lines.append("JMP event1, expired")

    deadline_check()
    lines += ["WAIT high4", "IN left6", "WAIT low4"]
    deadline_check()
    lines += ["JMP xnz, receive_bit", "hold:", "SET clearpins, 16",
              "PUSH", "EVENT set0"]
    if timer:
        lines += ["approval:", "JMP event1, expired", "IN right0, 1",
                  "ALU and, 128", "JMP nonzero, approval"]
    else:
        lines.append("approval:")
    # For deadline, full FIFO was established through the public loopback.
    # For per_wait, each PULL has its own native timeout and resets on success.
    lines += ["PULL", "PULL", "PULL", "PULL"]
    deadline_check()
    # Candidate ticks are 40 ns: eight ticks provide 320 ns of SDA setup
    # before releasing SCL. The reference's single 260 ns tick suffices.
    lines += ["SET clearpins, 64 @ 7" if timer else "SET clearpins, 64",
              "SET setpins, 16", "WAIT high4"]
    deadline_check()
    lines.append("WAIT low4")
    deadline_check()
    lines += ["SET setpins, 64", "JMP ynz, receive_byte",
              "complete:", "EVENT clear0", "HALT",
              "expired:", "EVENT clear0", "HALT"]
    return "\n".join(lines) + "\n"


def firmware(kind="deadline", source_root=DEFAULT_SOURCE):
    """Compile public, outcome-independent firmware for the fixed contract."""
    if kind not in ("per_wait", "deadline"):
        raise ValueError("kind must be 'per_wait' or 'deadline'")
    timer = kind == "deadline"
    assembler = original._assembler(source_root)
    engines = []
    specifications = [(_uart_source(timer), 8, 0, UART_DIVIDER, 0),
                      (_target_source(timer), 80, 80,
                       1 if timer else PER_WAIT_DIVIDER,
                       0 if timer else PER_WAIT_TIMEOUT)]
    for index, (source, ownership, open_drain, divider, timeout) in enumerate(specifications):
        program = assembler.assemble(source)
        words = list(program.words)
        engines.append(dict(engine=index, source=source, words=words,
            labels=program.labels, word_count=len(words), bits_per_word=24,
            instruction_bits=24 * len(words), ownership_mask=ownership,
            open_drain_mask=open_drain, divider=divider, timeout=timeout,
            register_writes=[[8, ownership], [9, open_drain],
                             [10, divider & 255], [11, divider >> 8],
                             [12, timeout & 255], [13, timeout >> 8]],
            words_sha256=hashlib.sha256(b"".join(w.to_bytes(3, "big") for w in words)).hexdigest()))
    return dict(schema="stalled-host-tempo-firmware-v1", kind=kind,
        upstream_revision=original.REVISION, assembler_sha256=original.ASSEMBLER_SHA256,
        clock_hz=original.CLOCK_HZ, bits_per_word=24, engines=engines,
        total_words=sum(e["word_count"] for e in engines),
        total_instruction_bits=sum(e["instruction_bits"] for e in engines),
        arm=dict(address=0xfe, value=0xf3),
        host_tx_register=0x86, approval_packet_hex=APPROVAL_PACKET.hex(),
        host_page_requirement="Keep selected address bit7=1 while engine 1 is running",
        extra_loopback=timer,
        support_connections=([dict(source="uo_out[5]", destination="uio_in[0]",
                                   purpose="Selected engine TX-space status; low means FIFO full")]
                             if timer else []),
        pins=dict(sda=6, scl=4, uart=3, tx_space_feedback=0 if timer else None),
        retry=dict(stop_address=0x80, stop_value=0, restart_address=0x80,
                   restart_value=3, min_initialization_to_first_hold_us=25.6),
        timing=dict(deadline_us=DEADLINE_US, deadline_ps=DEADLINE_US * 1000000,
                    uart_bit_ticks=UART_BIT_TICKS, uart_tick_ps=UART_TICK_PS,
                    uart_bit_period_ps=UART_BIT_TICKS * UART_TICK_PS,
                    uart_payload_hex="55", timer_pairs=1250 if timer else None,
                    per_wait_timeout_ps=None if timer else
                        PER_WAIT_TIMEOUT * (PER_WAIT_DIVIDER + 1) * 20000),
        scope="Three-byte ACK target; normal independent controller clocks; total-deadline candidate uses an external FIFO-space loopback")


build = firmware


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=["per_wait", "deadline"], default="deadline")
    parser.add_argument("--source-root", type=Path, default=DEFAULT_SOURCE)
    args = parser.parse_args()
    print(json.dumps(firmware(args.kind, args.source_root), indent=2))


if __name__ == "__main__":
    main()
