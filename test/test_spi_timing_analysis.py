"""Boundary and differential checks for the bounded SPI timing analysis."""

from copy import deepcopy
import json
import random

import pytest

from tools.check_spi_timing import FIELDS, validate_replay
from tools.protocol_program import direction, halt, pause, spi_target_program
from tools.spi_timing_contract import (
    Machine, TimingCase, UNITS, phase_bounds, requirements, run_case,
)
from tools.spi_timing_program import spi_timing_program


def test_original_generator_is_preserved():
    for watchdog in (1, 256, 4095):
        original = spi_target_program(watchdog)
        baseline = spi_timing_program("baseline", watchdog)
        corrected = spi_timing_program("early_reply", watchdog)
        assert baseline.words == original
        assert len(original) == len(corrected.words) == 22
        assert [i for i, (left, right) in enumerate(zip(original, corrected.words))
                if left != right] == [13, 14]
        assert spi_target_program(watchdog) == original


@pytest.mark.parametrize("program", [
    [], [0] * 65, [True], [-1], [65536], [1.0], ["0000"],
    [0x0001], [0x1010], [0x3040], [0x4101], [0x4200], [0x4301],
    [0x5010], [0x6000], [0x6100], [0x7040], [0x8008], [0x9008],
    [0xA000], [0xB010], [0xC000], [0xD001], [0xF010],
])
def test_unsupported_and_reserved_encodings_fail_closed(program):
    with pytest.raises(ValueError):
        Machine(program)


@pytest.mark.parametrize("case", [
    (-1, 5, 4, 0), (256, 5, 4, 0), (True, 5, 4, 0),
    (0, 0, 4, 0), (0, 5, 4097, 0), (0, 5, 4, -1),
    (0, 5, 4, 16), (0, 5, 4, 0.5),
])
def test_invalid_waveform_parameters_are_rejected(case):
    with pytest.raises(ValueError):
        TimingCase(*case)


def test_invalid_fetch_and_empty_loop_release_outputs():
    for final in (0x303F, 0x7000):
        machine = Machine([0x1000, 0xB002, final])
        for _ in range(5):
            machine.step(10)
        assert machine.fault and not machine.running and machine.direction == 0
        assert machine.output == 0


def test_watchdog_expires_during_wait_and_releases_outputs():
    machine = Machine([0x1000, 0xB002, 0xE001, 0x2FFF, 0x0000])
    for _ in range(3):
        machine.step(10)
    assert machine.watchdog == 256 and machine.direction == 2
    for _ in range(255):
        machine.step(10)
    assert machine.running and not machine.fault and machine.direction == 2
    machine.step(10)
    assert machine.fault and not machine.running and machine.direction == 0


def test_correct_bytes_can_fail_the_explicit_timing_contract():
    case = TimingCase(0xA6, 5, 4, 1)
    baseline = run_case(spi_timing_program("baseline").words, case)
    corrected = run_case(spi_timing_program("early_reply").words, case)
    assert baseline["response"] == corrected["response"] == 0xA6
    assert baseline["command_readback"] == corrected["command_readback"] == 0xA6
    assert baseline["response_sample_units"][0] == corrected["response_sample_units"][0] == 1793
    assert baseline["setup_units"][0] == 1  # 3.125 ns despite the correct bit.
    assert corrected["setup_units"][0] == 17
    assert requirements(baseline, 0xA6) == dict(
        response=True, capture=True, drive=True, completion=True, setup=False, hold=True)
    assert all(requirements(corrected, 0xA6).values())


def test_tie_phase_and_open_phase_have_different_limits():
    baseline = spi_timing_program("baseline").words
    exact = run_case(baseline, TimingCase(0xA6, 5, 4, 0))
    interior = run_case(baseline, TimingCase(0xA6, 5, 4, 8))
    assert all(requirements(exact, 0xA6).values())
    assert not requirements(interior, 0xA6)["setup"]
    assert phase_bounds(exact, 0)[0] == UNITS
    assert phase_bounds(interior, 8)[0] == 0


def test_corrected_program_still_rejects_four_by_four():
    words = spi_timing_program("early_reply").words
    for command in (0x80, 0xA6, 0xFF):
        result = run_case(words, TimingCase(command, 4, 4, 8))
        verdict = requirements(result, command)
        assert all(verdict[key] for key in ("response", "capture", "drive", "completion", "hold"))
        assert not verdict["setup"]
        assert phase_bounds(result, 8)[0] == 0
    # A leading zero was already driven; the checker must not invent a late
    # transition merely because the first response SHIFT retired late.
    unchanged_first_bit = run_case(words, TimingCase(0x55, 4, 4, 8))
    assert all(requirements(unchanged_first_bit, 0x55).values())


def test_unchanged_bits_do_not_reset_the_stability_clock():
    words = spi_timing_program("baseline").words
    result = run_case(words, TimingCase(0, 5, 4, 1))
    # The initial driven zero remains the same through the complete response.
    assert len(result["miso_transitions"]) == 2
    enabled_at = result["miso_transitions"][0]["time_units"]
    assert result["setup_units"] == [time - enabled_at for time in result["response_sample_units"]]
    assert all(requirements(result, 0).values())


def test_output_release_ends_hold_even_without_a_voltage_change():
    result = run_case(spi_timing_program("early_reply").words, TimingCase(0xFF, 5, 4, 8))
    penultimate, release = result["miso_transitions"][-2:]
    assert penultimate["value"] == release["value"] == 1
    assert penultimate["enabled"] and not release["enabled"]
    assert result["hold_units"][-1] == release["time_units"] - result["response_sample_units"][-1]
    assert not any(result["hold_censored"])


def test_censored_holds_are_observation_bounds_with_zero_phase_slope():
    # Deliberately not a valid target: it never releases and drives during CS high.
    words = [direction(2), pause()]
    reference = run_case(words, TimingCase(0, 5, 4, 8))
    assert all(reference["hold_censored"])
    assert reference["hold_units"][-1] == (5 + 4 + 32) * UNITS
    assert not requirements(reference, 0)["drive"]
    for phase in range(1, UNITS):
        result = run_case(words, TimingCase(0, 5, 4, phase))
        assert result["hold_units"] == reference["hold_units"]
        assert phase_bounds(result, phase) == phase_bounds(reference, 8)


@pytest.mark.parametrize("variant", ["baseline", "early_reply"])
@pytest.mark.parametrize("widths", [(4, 4), (4, 5), (5, 4), (5, 5), (12, 12)])
def test_dense_open_phases_match_derived_affine_bounds(variant, widths):
    words = spi_timing_program(variant).words
    for command in (0, 1, 0x55, 0x80, 0xA6, 0xFF):
        reference = run_case(words, TimingCase(command, *widths, 8))
        bounds = phase_bounds(reference, 8)
        for phase in range(1, UNITS):
            result = run_case(words, TimingCase(command, *widths, phase))
            assert result["miso_transitions"] == reference["miso_transitions"]
            for field in ("response", "command_readback", "response_enabled", "ownership_ok",
                          "fault", "paused", "released", "hold_censored"):
                assert result[field] == reference[field]
            assert result["setup_units"] == [value + phase - 8 for value in reference["setup_units"]]
            assert result["hold_units"] == [value if censored else value - (phase - 8)
                                            for value, censored in zip(reference["hold_units"],
                                                                       reference["hold_censored"])]
            assert phase_bounds(result, phase) == bounds


def test_supported_instruction_model_against_existing_independent_reference():
    # Reference predates this timing checker and receives a separately maintained
    # two-stage sample history; the test never feeds it Machine.sync.
    from test_programmable_output import Reference

    rng = random.Random(20260921)
    programs = []
    for _ in range(80):
        words = []
        for _ in range(24):
            op = rng.choice((1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 13, 14, 15))
            arg = {1: lambda: rng.randrange(16), 2: lambda: rng.randrange(8),
                   3: lambda: rng.randrange(30),
                   4: lambda: rng.choice((rng.randrange(256), 0x100, 0x300)),
                   5: lambda: rng.randrange(16), 6: lambda: rng.randrange(1, 5),
                   7: lambda: rng.randrange(24), 8: lambda: rng.randrange(8),
                   9: lambda: rng.randrange(8), 11: lambda: rng.randrange(16),
                   13: lambda: 0, 14: lambda: rng.randrange(3),
                   15: lambda: rng.randrange(16)}[op]()
            words.append(op << 12 | arg)
        programs.append(words + [halt()])
    programs += [spi_timing_program(variant).words for variant in ("baseline", "early_reply")]
    for words in programs:
        machine, reference, pipeline = Machine(words), Reference(words), [10, 10]
        for _ in range(300):
            raw = rng.randrange(16)
            reference.step(pipeline[1])
            pipeline = [raw, pipeline[0]]
            machine.step(raw)
            for new, old in (("output", "output"), ("direction", "direction"),
                             ("tx", "tx"), ("rx", "rx"), ("count", "count"),
                             ("watchdog", "limit"), ("running", "running"),
                             ("paused", "paused"), ("fault", "fault")):
                assert getattr(machine, new) == getattr(reference, old), (words, new)
            # Faulted internal PC/wait state is not externally observable; the
            # older Reference leaves it unspecified after its fail() helper.
            if not machine.fault:
                assert machine.pc == reference.pc and machine.wait == reference.wait


def test_replay_validation_rejects_missing_duplicate_or_changed_observations(tmp_path):
    result = run_case(spi_timing_program("early_reply").words, TimingCase(0xA6, 5, 4, 8))
    expected = {field: result[field] for field in FIELDS}
    cases = [dict(id="control", variant="early_reply", high_clocks=5, low_clocks=4,
                  command=0xA6, expected=expected)]
    good = dict(status="passed", mismatches=[], cases=[dict(id="control", **expected)])
    xml, metrics = tmp_path / "results.xml", tmp_path / "metrics.json"
    xml.write_text('<testsuites><testsuite><testcase classname="test_spi_timing_contract" '
                   'name="spi_timing_witnesses_replay" /></testsuite></testsuites>')
    metrics.write_text(json.dumps(good))
    assert validate_replay(xml, metrics, cases)[0]
    changed = deepcopy(good)
    changed["cases"][0]["setup_units"][0] += 1
    for bad in (dict(good, cases=[]), dict(good, cases=good["cases"] * 2),
                dict(good, status="incomplete"), dict(good, mismatches=["mismatch"]), changed):
        metrics.write_text(json.dumps(bad))
        assert not validate_replay(xml, metrics, cases)[0]
    metrics.write_text(json.dumps(good))
    xml.write_text('<testsuites><testsuite><testcase classname="test_spi_timing_contract" '
                   'name="spi_timing_witnesses_replay"><skipped /></testcase></testsuite></testsuites>')
    assert not validate_replay(xml, metrics, cases)[0]
