# SPDX-License-Identifier: Apache-2.0
"""Repeated, preloaded MAX31855 read frames on an unchanged Buscraft engine.

Logical pins are SO=0, SCLK=1 and active-low CS=2; reserve only SO. A profile
holds one raw 32-bit result. There is no conversion model or host service
during a frame. Four byte loops fit the engine's byte-sized shift register:
LOAD reverses each byte because SHIFT emits its least significant bit first.

CS falling starts a reply with D31 already available before the first rising
SCLK edge. Each subsequent falling edge advances the data. The final bit is
held until deselection; extra clocks do not restart the frame. CS is checked
throughout clock polling and at every bit, including the byte boundaries.
An interrupted frame releases SO and rearms without a host command. START
with CS low waits for a deselection before enabling SO.

The fixture contract is 20 MHz core with at least 64 core clocks for each
SCLK half-period, CS setup, final clock hold and deselection gap. SO release
is allowed up to 16 core clocks after CS rises. These are digital simulation
acceptance bounds, not the manufacturer's electrical timing specification.
LIMIT arms once per selected frame, before SO is enabled. It is disarmed
after release in idle; expiry faults/releases and requires a host restart.
Automatic abort recovery needs at least 16 watchdog clocks remaining.
"""

from tools.hardware_profile import ROUTING
from tools.protocol_program import (
    Assembler,
    Program,
    _integer,
    count,
    direction,
    limit,
    load,
    out,
    reverse_byte,
    shift,
    wait_pin,
)


SO = 0
SCLK = 1
CS = 2
WRITABLE_MASK = 1 << SO
MIN_HALF_PERIOD_CLOCKS = 64
MIN_CS_SETUP_CLOCKS = 64
MIN_CS_HOLD_CLOCKS = 64
MIN_CS_HIGH_CLOCKS = 64
MAX_DESELECT_RELEASE_CLOCKS = 16
STARTUP_DESELECTED_CLOCKS = 64


def assembled_program(raw_word, watchdog=64, profile=ROUTING) -> Program:
    """Return instruction words and named boundaries for one constant result.

    Raw transport patterns are accepted even if their reserved/fault bits do
    not describe a valid sensor result. The independent fixture distinguishes
    these from sensor profiles. A positive watchdog must cover the full frame
    plus the selected hold; the default gives 16,384 core clocks (819.2 us).
    """
    if profile != ROUTING:
        raise ValueError("MAX31855 experiment requires the flex-v3 profile")
    raw_word = _integer(raw_word, 0, 0xFFFFFFFF, "raw result")
    watchdog = _integer(watchdog, 1, 4095, "watchdog units")
    p = Assembler(profile)

    p.label("release")
    p.emit(direction(0), out(0), limit(0))
    p.label("wait_deselected")
    p.emit(wait_pin(CS, 1))
    p.label("wait_selected")
    p.emit(wait_pin(CS, 0))
    p.label("selected_limit")
    p.emit(limit(watchdog), direction(WRITABLE_MASK))

    def check_cs(label):
        p.label("active_cs_" + label)
        p.branch("jpin", "release", CS, 1)

    def wait_level(label, level, matched):
        # A plain WAITPIN on SCLK would miss deselection on a stopped clock.
        p.label(label)
        check_cs(label)
        p.branch("jpin", matched, SCLK, level)
        p.branch("jmp", label)

    for byte_index in range(4):
        byte = (raw_word >> (24 - 8 * byte_index)) & 0xFF
        prefix = "byte%d_" % byte_index
        p.label(prefix + "load")
        p.emit(load(reverse_byte(byte)), count(8))
        p.label(prefix + "bit")
        check_cs(prefix + "bit")
        p.emit(shift(SO))
        wait_level(prefix + "high", 1, prefix + "low")
        wait_level(prefix + "low", 0, prefix + "count")
        p.label(prefix + "count")
        p.branch("loop", prefix + "bit")

    p.label("frame_complete")
    p.emit(wait_pin(CS, 1))
    p.branch("jmp", "release")
    return p.finish()


def spi_sensor_program(raw_word, watchdog=64, profile=ROUTING):
    """Return downloadable words; see the module's explicit timing contract."""
    return assembled_program(raw_word, watchdog, profile).words
