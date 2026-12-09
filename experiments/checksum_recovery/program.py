# SPDX-License-Identifier: Apache-2.0
"""Recoverable fixed-length SPI checksum target on the byte-operation candidate.

Logical pins: MOSI=0, MISO=1, SCLK=2, active-low CS=3. Only MISO may drive.
Each selection receives the configured number of MSB-first payload bytes and
returns one MSB-first sum/CRC byte. Payload data is sampled from the pins and
does not appear in the instruction image. This computes a checksum reply; it
does not accept or validate a transmitted checksum field.

Every SCLK wait polls CS. A partial request or reply is abandoned when CS rises;
outputs release and the next selection starts with a zero accumulator. START
while CS is low waits for a high level before accepting a frame. After the last
reply falling edge, MISO releases and further clocks are ignored until CS rises.

Prospective digital contract, with a continuously running project clock:
SCLK starts low; each high/low phase, CS setup and CS-high interval lasts at
least 32 core clocks. MISO releases within 16 core clocks of CS rising if the
watchdog has at least that recovery margin remaining. The common 20/40 MHz
test contract uses 1600 ns phases/setup/high and an 800 ns release bound. No
additional payload-to-reply gap is needed beyond the ordinary low phase.

CRC computation is split by a CS check. The longest active path between CS
checks is nine executed clocks, including final-byte CRC work, the byte-loop
decision and reply preparation. The 16-clock allowance covers this gap, the
two input synchronizer stages, execution's observation of their previous
values and the branch to DIR. These are simulation contracts, not pad or
metastability guarantees.

LIMIT arms once per selection before output enable, and is never refreshed
inside a frame. A selected peer that stops SCLK therefore faults and releases
the bus after watchdog*256 clocks. Timeout deliberately requires host restart
of that engine; ordinary deselection before expiry rearms without host service.
The clock wrapper preserves a default 13.1072 ms budget at 20 and 40 MHz, enough
for 255 payload bytes plus a reply at the tested 312.5 kHz SPI rate.
"""

from tools.hardware_profile import ROUTING
from tools.protocol_program import (
    Assembler, BYTE_INSTRUCTION_SET, Program, _integer,
    acc_add_rx, acc_load, acc_xor_rx, copy_rx, count, crc_lsb, crc_msb,
    direction, in_bit, limit, out, rx_from_acc, set_pin, shift, wait_pin,
)


ALGORITHMS = ("sum8", "crc8_smbus", "crc8_maxim")
MOSI, MISO, SCLK, CS = 0, 1, 2, 3
WRITABLE_MASK = 1 << MISO
MIN_HALF_PERIOD_CLOCKS = 32
MIN_CS_SETUP_CLOCKS = 32
MIN_CS_HIGH_CLOCKS = 32
MAX_DESELECT_RELEASE_CLOCKS = 16
STARTUP_DESELECTED_CLOCKS = 32
DEFAULT_WATCHDOG_20MHZ = 1024


def assembled_program(length, algorithm, watchdog=DEFAULT_WATCHDOG_20MHZ,
                      profile=ROUTING) -> Program:
    """Assemble one fixed-length algorithm; watchdog is in 256-clock units."""
    if profile != ROUTING:
        raise ValueError("checksum recovery requires the experimental flex-v3 candidate")
    length = _integer(length, 1, 255, "payload length")
    watchdog = _integer(watchdog, 1, 4095, "watchdog units")
    if type(algorithm) is not str or algorithm not in ALGORITHMS:
        raise ValueError("unknown checksum algorithm")
    p = Assembler(profile, instruction_set=BYTE_INSTRUCTION_SET)
    p.label("release")
    p.emit(direction(0), out(0), limit(0))
    p.label("wait_deselected")
    p.emit(wait_pin(CS, 1))
    p.label("wait_selected")
    p.emit(wait_pin(CS, 0), limit(watchdog), acc_load(0), count(length),
           direction(WRITABLE_MASK))

    def check_cs():
        p.branch("jpin", "release", CS, 1)

    def wait_level(label, level, matched):
        p.label(label)
        check_cs()
        p.branch("jpin", matched, SCLK, level)
        p.branch("jmp", label)

    # There is only one loop counter. Unroll the eight bit polls so COUNT can
    # count whole payload bytes, with identical firmware size for all lengths.
    p.label("receive")
    for bit in range(8):
        low, high, sample = ("receive_%d_%s" % (bit, name)
                             for name in ("low", "high", "sample"))
        wait_level(low, 0, high)
        wait_level(high, 1, sample)
        p.label(sample)
        check_cs()
        p.emit(in_bit(MOSI))

    p.label("accumulate")
    check_cs()
    if algorithm == "sum8":
        p.emit(acc_add_rx())
    else:
        p.emit(acc_xor_rx())
        step = crc_msb(0x07) if algorithm == "crc8_smbus" else crc_lsb(0x8C)
        p.emit(*([step] * 4))
        p.label("crc_midpoint")
        check_cs()
        p.emit(*([step] * 4))
    p.branch("loop", "receive")
    p.emit(rx_from_acc(), copy_rx(reverse=True), count(8))

    wait_level("reply_low", 0, "emit_reply_bit")
    p.label("emit_reply_bit")
    check_cs()
    p.emit(shift(MISO))
    wait_level("reply_high", 1, "reply_count")
    p.label("reply_count")
    p.branch("loop", "reply_low")
    wait_level("last_reply_low", 0, "reply_complete")
    p.label("reply_complete")
    p.emit(set_pin(MISO, 0, enable=True), wait_pin(CS, 1))
    p.branch("jmp", "release")
    return p.finish()


def checksum_recovery_program(length, algorithm, clock_hz=20_000_000,
                              watchdog=None) -> Program:
    """Select the default wall-time budget, or an explicit watchdog unit count.

    The clock is a caller declaration and does not configure connected hardware.
    40 MHz and byte operations require the experimental candidate.
    """
    if type(clock_hz) is not int or clock_hz not in (20_000_000, 40_000_000):
        raise ValueError("clock_hz must be 20000000 or 40000000")
    if watchdog is None:
        watchdog = DEFAULT_WATCHDOG_20MHZ * (clock_hz // 20_000_000)
    return assembled_program(length, algorithm, watchdog)
