# SPDX-License-Identifier: Apache-2.0
"""Explicit, incompatible ASIC interfaces for host tools and evidence records.

This module describes the interface; independent waveform auditors must still
check their own decoding against the public ports. It never touches hardware.
"""
from itertools import islice


LEGACY = "legacy-v1"
FLEX = "flex-v2"
ROUTING = "flex-v3"
SRAM = "flex-sram-512"
QUAD = "flex-quad-512"
WIDE = "flex-quad-wide-v1"
PROFILES = (LEGACY, FLEX, ROUTING, SRAM, QUAD, WIDE)


def routes(pin_mapping, writable_mask):
    """Validate one route descriptor; peer ownership is checked by the chip."""
    try:
        mapping = tuple(islice(pin_mapping, 5))
    except TypeError as error:
        raise ValueError("pin_mapping must contain four physical UIO indices") from error
    if len(mapping) != 4 or any(type(pin) is not int or not 0 <= pin <= 7 for pin in mapping):
        raise ValueError("pin_mapping must contain four physical UIO indices 0..7")
    if type(writable_mask) is not int or not 0 <= writable_mask <= 15:
        raise ValueError("writable_mask must be an integer 0..15")
    owned = [pin for logical, pin in enumerate(mapping) if writable_mask & (1 << logical)]
    if len(owned) != len(set(owned)):
        raise ValueError("Writable logical pins must own distinct physical pins")
    return mapping, writable_mask


def logical_to_physical(value, pin_mapping):
    """Map a logical four-bit vector; permissions are applied separately."""
    if type(value) is not int or not 0 <= value <= 15:
        raise ValueError("Logical pin value must be an integer 0..15")
    mapping, _ = routes(pin_mapping, 0)
    result = 0
    for logical, physical in enumerate(mapping):
        if value & (1 << logical):
            result |= 1 << physical
    return result


def physical_to_logical(value, pin_mapping):
    if type(value) is not int or not 0 <= value <= 255:
        raise ValueError("Physical pin value must be an integer 0..255")
    mapping, _ = routes(pin_mapping, 0)
    return sum(((value >> physical) & 1) << logical for logical, physical in enumerate(mapping))


def profile(name=LEGACY, engine=0, pin_mapping=None, writable_mask=None):
    if name not in PROFILES:
        raise ValueError("Unknown hardware profile: " + str(name))
    configurable_pins = name in (ROUTING, SRAM, QUAD, WIDE)
    multi_engine = name != LEGACY
    engines = 4 if name in (QUAD, WIDE) else 2 if multi_engine else 1
    if type(engine) is not int or not 0 <= engine < engines:
        raise ValueError("Engine is outside the selected hardware profile")
    shift = (engine % 2) * 4 if multi_engine else 4
    default_mapping = tuple(range(shift, shift + 4))
    if not configurable_pins and (pin_mapping is not None or writable_mask is not None):
        raise ValueError("Explicit pin routing requires a profile with configurable pins")
    default_mask = 0 if engine >= 2 else 15
    mapping, mask = routes(default_mapping if pin_mapping is None else pin_mapping,
                           default_mask if writable_mask is None else writable_mask)
    if name in (SRAM, QUAD, WIDE):
        program_words = 512
        top = "tt_um_stephen_ebert_flex6" if name in (QUAD, WIDE) else "tt_um_stephen_ebert_flex512"
    else:
        program_words = 128 if multi_engine else 64
        top = "tt_um_stephen_ebert_flex" if multi_engine else "tt_um_stephen_ebert_protocol"
    if name in (QUAD, WIDE):
        rtl_sources = ("src/flex_core.v", "src/flex_loader.v", "src/shared_sram.v", "src/flex_top_6.v")
    elif configurable_pins:
        rtl_sources = ("src/flex_top.v", "src/flex_loader.v", "src/flex_core.v")
        if name == SRAM:
            rtl_sources = ("src/flex_top_512.v",) + rtl_sources
    elif name == FLEX:
        rtl_sources = ("experiments/flexibility/rtl/flex_top.v",
                       "experiments/flexibility/rtl/flex_loader.v",
                       "experiments/flexibility/rtl/flex_core.v")
    else:
        rtl_sources = ("src/project.v", "src/programmable_output.v")
    return dict(name=name, engine=engine, engines=engines, program_words=program_words,
                pin_shift=shift if mapping == default_mapping else None,
                pin_mapping=mapping, writable_mask=mask,
                configurable_pins=configurable_pins,
                pico_uio_oe=0 if multi_engine else 7,
                running_mask=0x20 if multi_engine else 0x10,
                done_paused_mask=0x40 if multi_engine else 0x20,
                error_mask=0x80 if multi_engine else 0xC0,
                top=top, rtl_sources=rtl_sources)
