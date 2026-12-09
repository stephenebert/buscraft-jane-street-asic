"""Checks for the direct RTL baseline's independent fixture construction."""

from copy import deepcopy

import pytest

from test_uart_timing_baseline import (
    BIT_UNIT_PS, CORE_PS, assess, canonical_digest, phase_representatives, validate_contract,
)


def contract():
    return dict(schema_version=1, name="baseline_helper_control", protocol="uart_rx",
                program=[0xB000, 0xD000], commands=[0, 0x55, 0xAA, 0xFF],
                timing=dict(bit_period_units=[511, 512, 513], end_guard_clocks=64),
                model="ideal_two_stage_common_phase")


def test_exact_contract_domain_and_canonical_identity():
    value = contract()
    assert validate_contract(value) == ([0, 0x55, 0xAA, 0xFF], [511, 512, 513], 64)
    reordered = dict(reversed(list(value.items())))
    assert canonical_digest(value) == canonical_digest(reordered)
    changed = deepcopy(value)
    changed["program"][0] = 0xB001
    assert canonical_digest(value) != canonical_digest(changed)
    value["commands"] = "all"
    assert validate_contract(value)[0] == list(range(256))


@pytest.mark.parametrize("field,value", [
    ("schema_version", True), ("schema_version", 2), ("name", ""),
    ("protocol", "spi_echo"), ("model", "jitter"),
    ("program", []), ("program", [0] * 65), ("program", [True]),
    ("program", [-1]), ("program", [65536]), ("program", "0000"),
    ("commands", []), ("commands", [0, 0]), ("commands", [True]),
    ("commands", [-1]), ("commands", [256]), ("commands", "some"),
])
def test_invalid_contract_fields_rejected(field, value):
    item = contract()
    item[field] = value
    with pytest.raises(ValueError):
        validate_contract(item)


@pytest.mark.parametrize("timing", [
    {}, {"bit_period_units": [512]}, {"bit_period_units": [512], "end_guard_clocks": 64, "extra": 1},
    dict(bit_period_units=[], end_guard_clocks=64),
    dict(bit_period_units=[512, 511], end_guard_clocks=64),
    dict(bit_period_units=[512, 512], end_guard_clocks=64),
    dict(bit_period_units=[15], end_guard_clocks=64),
    dict(bit_period_units=[4097], end_guard_clocks=64),
    dict(bit_period_units=[512.0], end_guard_clocks=64),
    dict(bit_period_units=[True], end_guard_clocks=64),
    dict(bit_period_units=[512], end_guard_clocks=-1),
    dict(bit_period_units=[512], end_guard_clocks=1025),
    dict(bit_period_units=[512], end_guard_clocks=True),
])
def test_invalid_timing_domain_rejected(timing):
    item = contract()
    item["timing"] = timing
    with pytest.raises(ValueError):
        validate_contract(item)


def test_unknown_or_missing_top_level_fields_rejected():
    for item in (dict(contract(), expected={}), {key: value for key, value in contract().items()
                                               if key != "model"}):
        with pytest.raises(ValueError):
            validate_contract(item)


@pytest.mark.parametrize("period", [480, 511, 512, 513, 520])
def test_phase_representatives_cover_each_event_order_boundary_and_open_cell(period):
    representatives = phase_representatives(period)
    offsets = [index * period * BIT_UNIT_PS for index in range(11)]
    # Find coincidences independently by direct inspection of every integer-ps
    # phase, rather than reproducing the baseline's rounding formula.
    exact = sorted(phase for phase in range(CORE_PS)
                   if any((phase + offset) % CORE_PS == 0 for offset in offsets))
    assert representatives[::2] == exact
    assert len(representatives) == 2 * len(exact)
    for index, left in enumerate(exact):
        right = exact[index + 1] if index + 1 < len(exact) else CORE_PS
        representative = representatives[index * 2 + 1]
        assert left < representative < right
        # First sampling edges and coincidence flags must remain unchanged
        # throughout each open cell, including its immediate neighbours.
        def signature(phase):
            return tuple(((phase + offset + CORE_PS - 1) // CORE_PS,
                          (phase + offset) % CORE_PS == 0) for offset in offsets)
        target = signature(representative)
        for phase in {left + 1, right - 1, *range(left + 1, right, 137)}:
            assert signature(phase) == target
    if period % 16 == 0:
        assert representatives == [0, CORE_PS // 2]


@pytest.mark.parametrize("period", [15, 4097, 512.0, True, "512"])
def test_phase_generator_rejects_invalid_periods(period):
    with pytest.raises(ValueError):
        phase_representatives(period)


def test_requirements_distinguish_correct_data_completion_and_pad_ownership():
    good = dict(readback=0x96, paused=True, fault=False, released=True, ownership_ok=True)
    assert assess(good, 0x96) == dict(data=True, completion=True, ownership=True)
    assert assess(dict(good, readback=None), 0x96) == dict(data=False, completion=True, ownership=True)
    assert assess(dict(good, paused=False), 0x96) == dict(data=True, completion=False, ownership=True)
    assert assess(dict(good, fault=True), 0x96) == dict(data=True, completion=False, ownership=True)
    # Final release must not conceal an earlier illegal pad drive.
    assert assess(dict(good, ownership_ok=False), 0x96) == dict(data=True, completion=True, ownership=False)
    assert assess(dict(good, released=False), 0x96) == dict(data=True, completion=True, ownership=False)
