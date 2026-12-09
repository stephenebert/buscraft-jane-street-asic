# SPDX-License-Identifier: Apache-2.0
"""Recovering mode-0 SPI echo target for the unchanged flex-v3 instruction set.

This is a firmware experiment, separate from the qualified release's examples.
Logical pins are MOSI=0, MISO=1, SCLK=2 and active-low CS=3. Reserve only
MISO for output (writable mask 0b0010); the other engine may run independently.

Each selection receives one MSB-first command byte and returns it MSB-first
during the following byte. MISO is zero during command reception. After the
last reply bit's falling edge MISO releases; further clocks under the same
selection are ignored. CS must rise to begin another command. RX contains the
command after eight input bits, but partial reception also changes RX: it is
not a completed-frame flag or a history buffer.

The target polls CS during every SCLK wait. Deselecting a partial command or
reply releases MISO and rearms without a host operation. All eight command
samples replace any preceding partial RX byte before it is copied to TX.
START with CS already low waits for a high level before accepting a frame.

Digital timing contract (core clocks, with an uninterrupted project clock):
* SCLK must start low and remain low throughout CS setup.
* Each SCLK low/high phase is at least MIN_HALF_PERIOD_CLOCKS.
* CS assertion precedes the first rising SCLK edge by MIN_CS_SETUP_CLOCKS.
* CS stays high for at least MIN_CS_HIGH_CLOCKS between selections.
* MISO output enable clears within MAX_DESELECT_RELEASE_CLOCKS of CS rising,
  provided CS remains high as specified. It is not combinationally gated by CS.

The constants conservatively cover two input synchronizer stages, execution's
observation of their previous values, three-instruction polling loops and the
unpolled byte-boundary work. With stable synchronous stimulus the longest gap
between active-frame CS checks is five executed clocks; branch-to-DIR adds one
clock. The 16-clock release allowance includes more margin than that path.
The 32-clock phase/setup/high qualification minima also allow cleanup and
rearming. These are prospective simulation contracts until the separate test
fixture passes, not pad-delay or metastability guarantees.

LIMIT arms once per selection, before MISO is enabled. No active-frame loop
refreshes it. A peer that holds CS low and stops SCLK therefore faults and
releases after watchdog*256 clocks. Such a timeout deliberately needs host
restart; automatic recovery requires at least the 16-clock recovery margin
remaining on the watchdog when CS rises. Expiry takes priority over polling.
The watchdog is disarmed only after outputs are released in safe idle.
"""

from tools.hardware_profile import ROUTING
from tools.protocol_program import (
    Assembler,
    Program,
    _integer,
    copy_rx,
    count,
    direction,
    in_bit,
    limit,
    out,
    set_pin,
    shift,
    wait_pin,
)


MOSI = 0
MISO = 1
SCLK = 2
CS = 3
WRITABLE_MASK = 1 << MISO
MIN_HALF_PERIOD_CLOCKS = 32
MIN_CS_SETUP_CLOCKS = 32
MIN_CS_HIGH_CLOCKS = 32
MAX_DESELECT_RELEASE_CLOCKS = 16
STARTUP_DESELECTED_CLOCKS = 32


def assembled_program(watchdog=256, profile=ROUTING) -> Program:
    """Return words and named instruction boundaries for the recovery fixture.

    The watchdog must cover the entire selected transaction, including the
    final CS hold. A small explicit value remains useful for timeout tests.
    """
    if profile != ROUTING:
        raise ValueError("SPI recovery experiment requires the flex-v3 profile")
    watchdog = _integer(watchdog, 1, 4095, "watchdog units")
    p = Assembler(profile)

    p.label("release")
    p.emit(direction(0), out(0), limit(0))
    p.label("wait_deselected")
    p.emit(wait_pin(CS, 1))
    p.label("wait_selected")
    p.emit(wait_pin(CS, 0), limit(watchdog), count(8), direction(WRITABLE_MASK))

    def wait_level(label, pin, level, matched):
        # WAITPIN alone could block forever on a stopped SCLK after CS rises.
        p.label(label)
        p.branch("jpin", "release", CS, 1)
        p.branch("jpin", matched, pin, level)
        p.branch("jmp", label)

    wait_level("receive_low", SCLK, 0, "receive_high")
    wait_level("receive_high", SCLK, 1, "sample")
    p.label("sample")
    p.branch("jpin", "release", CS, 1)
    p.emit(in_bit(MOSI))
    p.branch("loop", "receive_low")
    p.emit(copy_rx(reverse=True), count(8))

    wait_level("reply_low", SCLK, 0, "emit_reply_bit")
    p.label("emit_reply_bit")
    p.branch("jpin", "release", CS, 1)
    p.emit(shift(MISO))
    wait_level("reply_high", SCLK, 1, "reply_count")
    p.label("reply_count")
    p.branch("loop", "reply_low")

    wait_level("last_reply_low", SCLK, 0, "reply_complete")
    p.label("reply_complete")
    p.emit(set_pin(MISO, 0, enable=True))
    # Complete frames remain watchdog-bounded until the controller deselects.
    # MISO is already released here, so this single-level wait is harmless.
    p.emit(wait_pin(CS, 1))
    p.branch("jmp", "release")
    return p.finish()


def spi_recovery_program(watchdog=256, profile=ROUTING):
    """Return downloadable instruction words; see module timing contract."""
    return assembled_program(watchdog, profile).words
