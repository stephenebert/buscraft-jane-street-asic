"""Independent instruction and UART phase checks for shared timing analysis."""

import random

import pytest

from tools.program_timing import (
    PERIOD_PS, UNIT_PS, ProgramMachine, UartCase, analyze_uart_period,
    run_uart_case, uart_phase_cells, uart_requirements,
)
from tools.protocol_program import uart_rx_program


# Exact executable used by three independent pin-only Icarus replay fixtures.
# Their measured bytes/status are retained below; these tests need no build artifacts.
MEASURED_UART32 = [
    0xB000, 0xE100, 0x8004, 0x8000, 0x200E, 0xC007, 0x0001, 0x6008,
    0x201D, 0x9004, 0x201D, 0x7009, 0xC10E, 0x0001, 0xD000, 0x0000,
]


def _compare_with_reference(words, raw_inputs, initial_inputs=15, state=None):
    # This interpreter predates ProgramMachine and receives a separate input
    # history. Never use ProgramMachine.sync to feed the reference.
    from test_programmable_output import Reference

    machine, reference = ProgramMachine(words, initial_inputs), Reference(words)
    aliases = {"watchdog": "limit"}
    for name, value in (state or {}).items():
        setattr(machine, name, value)
        setattr(reference, aliases.get(name, name), value)
    pipeline = [initial_inputs, initial_inputs]
    observed_opcodes = set()
    for tick, raw in enumerate(raw_inputs):
        if (machine.running and machine.watchdog != 1 and not machine.paused
                and not machine.wait and 0 <= machine.pc < len(words)):
            observed_opcodes.add(words[machine.pc] >> 12)
        reference.step(pipeline[1])
        pipeline = [raw, pipeline[0]]
        machine.step(raw)
        for new, old in (("output", "output"), ("direction", "direction"),
                         ("tx", "tx"), ("rx", "rx"), ("count", "count"),
                         ("watchdog", "limit"), ("running", "running"),
                         ("paused", "paused"), ("fault", "fault")):
            assert getattr(machine, new) == getattr(reference, old), (tick, words, new)
        # Retained fault PC is not part of the external contract. The older
        # interpreter traps invalid instructions before incrementing its PC.
        if not machine.fault:
            assert machine.pc == reference.pc and machine.wait == reference.wait
    return machine, reference, observed_opcodes


def test_every_instruction_family_against_independent_reference():
    operands = {
        0: (0, 1, 4095), 1: range(16), 2: (0, 1, 7, 4095), 3: (0, 1, 63),
        4: (0, 1, 255, 0x100, 0x300), 5: range(16), 6: (1, 2, 255),
        7: (0, 1, 63), 8: range(8), 9: range(8), 10: (0, 0xA5, 255),
        11: range(16), 12: tuple((value << 8) | (pin << 6) | target
                               for value in (0, 1) for pin in range(4)
                               for target in (0, 1, 63)),
        13: (0,), 14: (0, 1, 4095), 15: range(16),
    }
    executed = set()
    for op, args in operands.items():
        for arg in args:
            for initial in (0, 15):
                words = [op << 12 | arg, 0x4000, 0x0000]
                _, _, seen = _compare_with_reference(
                    words, [initial ^ (tick & 15) for tick in range(18)], initial,
                    dict(output=9, direction=6, tx=0xA5, rx=0xA5, count=3))
                executed |= seen
    assert executed == set(range(16))


def test_seeded_random_control_flow_against_independent_reference():
    rng = random.Random(20260922)
    for _ in range(96):
        words = [0xE001]
        for _ in range(31):
            op = rng.randrange(16)
            args = {
                0: lambda: rng.choice((0, 1, 4095)), 1: lambda: rng.randrange(16),
                2: lambda: rng.randrange(9), 3: lambda: rng.randrange(64),
                4: lambda: rng.choice((rng.randrange(256), 0x100, 0x300)),
                5: lambda: rng.randrange(16), 6: lambda: rng.randrange(1, 9),
                7: lambda: rng.randrange(32), 8: lambda: rng.randrange(8),
                9: lambda: rng.randrange(8), 10: lambda: rng.randrange(256),
                11: lambda: rng.randrange(16), 12: lambda: rng.randrange(512),
                13: lambda: 0, 14: lambda: rng.randrange(3),
                15: lambda: rng.randrange(16),
            }
            words.append(op << 12 | args[op]())
        words.append(0)
        _compare_with_reference(words, [rng.randrange(16) for _ in range(400)],
                                rng.randrange(16))


def test_watchdog_priority_during_pause_and_conditional_instructions():
    machine, reference, _ = _compare_with_reference(
        [0x1000, 0xB00F, 0xE001, 0xD000], [15] * 258)
    assert machine.paused and machine.watchdog == 1 and machine.direction == 15
    machine.step(15)
    reference.step(15)
    assert machine.fault == bool(reference.fault)
    assert not machine.running and not machine.paused and machine.direction == 0
    # Expiration preempts every added control-flow operation, including TRAP.
    for word in (0x0001, 0xA000, 0xC101):
        machine, _, _ = _compare_with_reference([word, 0], [0], 0,
                                                dict(watchdog=1, rx=0xA5, direction=15))
        assert machine.fault and machine.pc == 0 and machine.rx == 0xA5


def test_initial_input_history_and_new_control_flow_use_old_synchronized_sample():
    # Initial history is externally configurable, not silently fixed to SPI idle.
    for initial in range(16):
        machine, _, _ = _compare_with_reference([0x9000, 0x9004, 0xD000],
                                                [initial ^ 15] * 3, initial)
        assert machine.rx == (0x80 if initial & 1 else 0)
    # At the first tick raw P0 is high, but JPIN must still see the initial low.
    machine = ProgramMachine([0xC003, 0x4001, 0, 0x4002, 0], initial_inputs=0)
    machine.step(15)
    assert machine.pc == 3
    machine.step(15)
    assert machine.tx == 2


@pytest.mark.parametrize("words", [
    [], [0] * 65, [True], [-1], [65536], [1.0], ["0000"],
    [0x1010], [0x3040], [0x4101], [0x4200], [0x4301], [0x5010],
    [0x6000], [0x6100], [0x7040], [0x8008], [0x9008], [0xA100],
    [0xB010], [0xC200], [0xD001], [0xF010],
])
def test_reserved_instructions_and_bad_programs_rejected(words):
    with pytest.raises(ValueError):
        ProgramMachine(words)


@pytest.mark.parametrize("value", [-1, 16, True, 0.5, "15"])
def test_invalid_initial_input_history_rejected(value):
    with pytest.raises(ValueError):
        ProgramMachine([0], initial_inputs=value)


@pytest.mark.parametrize("field,value", [
    ("command", -1), ("command", 256), ("command", True),
    ("bit_period_units", 15), ("bit_period_units", 65537),
    ("bit_period_units", 512.0), ("bit_period_units", True),
    ("start_phase_ps", -1), ("start_phase_ps", 50000),
    ("start_phase_ps", 0.5), ("start_phase_ps", False),
    ("end_guard_clocks", -1), ("end_guard_clocks", 1025),
    ("end_guard_clocks", True),
])
def test_invalid_uart_waveform_arguments_rejected(field, value):
    arguments = dict(command=0, bit_period_units=512, start_phase_ps=0, end_guard_clocks=64)
    arguments[field] = value
    with pytest.raises(ValueError):
        UartCase(**arguments)


@pytest.mark.parametrize("period", [15, 65537, 511.0, True])
def test_invalid_phase_partition_arguments_rejected(period):
    with pytest.raises(ValueError):
        uart_phase_cells(period)


@pytest.mark.parametrize("period", [16, 511, 512, 513, 65536])
def test_phase_partition_covers_every_boundary_and_open_interval(period):
    cells = uart_phase_cells(period)
    points = [cell for cell in cells if cell["kind"] == "point"]
    opens = [cell for cell in cells if cell["kind"] == "open"]
    # Determine coincidences independently by asking which phase makes an
    # external event time an exact core-clock multiple.
    exact = {phase for phase in range(PERIOD_PS)
             if any((phase + index * period * UNIT_PS) % PERIOD_PS == 0
                    for index in range(11))}
    assert {cell["representative_ps"] for cell in points} == exact
    assert len(opens) == len(points)
    ordered = sorted(exact)
    for index, (point, opened) in enumerate(zip(points, opens)):
        left = ordered[index]
        right = ordered[index + 1] if index + 1 < len(ordered) else PERIOD_PS
        assert point == dict(kind="point", left_ps=left, right_ps=left, representative_ps=left)
        assert opened["left_ps"] == left and opened["right_ps"] == right
        assert left < opened["representative_ps"] < right
    for phase in range(PERIOD_PS):
        matches = [cell for cell in cells if
                   (cell["kind"] == "point" and phase == cell["left_ps"]) or
                   (cell["kind"] == "open" and cell["left_ps"] < phase < cell["right_ps"])]
        assert len(matches) == 1


@pytest.mark.parametrize("period", [511, 512, 513])
@pytest.mark.parametrize("command", [0x00, 0x55, 0x80, 0xFF])
def test_dense_phases_inside_each_cell_have_identical_uart_outcomes(period, command):
    words = uart_rx_program(32)
    for cell in uart_phase_cells(period):
        expected = run_uart_case(words, UartCase(command, period, cell["representative_ps"]))
        if cell["kind"] == "point":
            phases = [cell["left_ps"]]
        else:
            left, right = cell["left_ps"], cell["right_ps"]
            phases = {left + 1, right - 1, cell["representative_ps"]}
            phases |= {left + (right - left) * part // 17 for part in range(1, 17)}
        for phase in phases:
            assert run_uart_case(words, UartCase(command, period, phase)) == expected


def test_one_picosecond_phase_difference_changes_coincident_input_sampling():
    # WAIT retires at tick0, IN at tick34 consumes the sample taken at tick32.
    # UART starts at tick32 exactly or 1ps later. No rounding to 1/16T is valid.
    words = [0x2021, 0x9000, 0xD000]
    exact = run_uart_case(words, UartCase(0, 512, 0))
    after = run_uart_case(words, UartCase(0, 512, 1))
    latest = run_uart_case(words, UartCase(0, 512, 49999))
    assert exact == dict(readback=0, paused=True, fault=False, released=True, ownership_ok=True)
    assert after == latest == dict(readback=1, paused=True, fault=False,
                                  released=True, ownership_ok=True)


@pytest.mark.parametrize("command,period,phase", [
    (0x96, 512, 0), (0xA5, 511, 1), (0x3C, 513, 49999),
])
def test_uart_model_matches_independently_measured_rtl_fixtures(command, period, phase):
    assert uart_rx_program(32) == MEASURED_UART32
    result = run_uart_case(MEASURED_UART32, UartCase(command, period, phase))
    assert result == dict(readback=command, paused=True, fault=False,
                          released=True, ownership_ok=True)
    assert all(uart_requirements(result, command).values())


def test_uart_summary_counts_failures_and_retains_a_replayable_counterexample():
    # A program that immediately stops cannot receive the supplied frame.
    words, commands = [0], (0, 0xA5)
    summary = analyze_uart_period(words, 512, commands=commands)
    assert summary["phase_cells"] == 2 and summary["cases"] == 4
    assert not summary["passed"]
    assert summary["failed_cases_by_requirement"] == dict(data=2, completion=4, ownership=0)
    witness = summary["counterexample"]
    case = UartCase(witness["command"], witness["bit_period_units"],
                    witness["start_phase_ps"], witness["end_guard_clocks"])
    assert run_uart_case(words, case) == witness["expected"]
    assert witness["violated"] == ["completion"]


def _assert_accelerated_matches_dense(words, case):
    dense = run_uart_case(words, case, accelerated=False)
    fast = run_uart_case(words, case, accelerated=True)
    assert fast == dense, (words, case, dense, fast)
    return fast


@pytest.mark.parametrize("receiver_period", [6, 31, 32])
def test_accelerated_uart_matches_dense_for_fractional_rates_and_phases(receiver_period):
    words = uart_rx_program(receiver_period)
    for bit_period in (receiver_period * 16 - 1, receiver_period * 16,
                       receiver_period * 16 + 1):
        for command in (0, 0x55, 0x80, 0xFF):
            for phase in (0, 1, 1562, 25000, 49999):
                for guard in (0, 64):
                    _assert_accelerated_matches_dense(
                        words, UartCase(command, bit_period, phase, guard))


@pytest.mark.parametrize("words", [
    [0x0000],                                      # Stopped core.
    [0x0001],                                      # Explicit TRAP.
    [0xD000],                                      # Pause with no watchdog.
    [0xE001, 0xD000],                               # Paused watchdog expires.
    [0xE001, 0x2FFF, 0x9000, 0xD000],               # Watchdog during WAIT.
    [0xE001, 0x8001, 0x9000, 0xD000],               # P1 remains high: blocked wait.
    [0x8000, 0x9000, 0x8004, 0x9000, 0xD000],       # Wait for actual P0 edges.
    [0x201F, 0x9000, 0xD000],                       # Near start, before sync.
    [0x2021, 0x9000, 0xD000],                       # Exact start sample tie.
    [0x2FFF, 0x9000, 0xD000],                       # WAIT beyond observation.
    [0x6008, 0x2020, 0x9000, 0x7001, 0xD000],       # Counted samples after waits.
    [0x1000, 0xB001, 0xE001, 0x8004, 0xD000],       # Self-driven low, then expiry.
    [0x1000, 0xB00F, 0x8004, 0xD000],               # Permanent self-driven wait.
    [0x1000, 0xB001, 0x2021, 0xB000, 0x8000, 0x9004, 0xD000],
    [0xE002, 0x8000, 0xC004, 0x0001, 0x9000, 0xA000, 0x3001, 0xD000],
])
def test_accelerated_idle_modes_preserve_dense_results_and_ownership(words):
    # Periods 255/256 straddle the paused watchdog's last observable edge with
    # a 64-clock guard. Other rates exercise early termination and long waits.
    for period, phase, guard, command in (
        (16, 0, 0, 0), (95, 1, 64, 0x55), (96, 49999, 0, 0x80),
        (255, 0, 64, 0xFF), (256, 0, 64, 0), (256, 1, 64, 0x55),
        (511, 3124, 0, 0x80), (512, 3125, 64, 0xFF),
        (513, 3126, 0, 0), (1025, 49999, 64, 0xA5),
    ):
        _assert_accelerated_matches_dense(words, UartCase(command, period, phase, guard))


def test_acceleration_does_not_skip_watchdog_expiry_at_observation_endpoint():
    words = [0xE001, 0xD000]
    before = _assert_accelerated_matches_dense(words, UartCase(0, 255, 0, 64))
    exact = _assert_accelerated_matches_dense(words, UartCase(0, 256, 0, 64))
    assert before == dict(readback=0, paused=True, fault=False,
                          released=True, ownership_ok=True)
    assert exact == dict(readback=0, paused=False, fault=True,
                         released=True, ownership_ok=True)


def test_acceleration_wait_end_and_input_tie_keep_one_picosecond_distinction():
    words = [0x2021, 0x9000, 0xD000]
    for guard in (0, 64):
        exact = _assert_accelerated_matches_dense(words, UartCase(0, 512, 0, guard))
        delayed = _assert_accelerated_matches_dense(words, UartCase(0, 512, 1, guard))
        assert exact["readback"] == 0 and delayed["readback"] == 1


def test_accelerated_seeded_programs_with_pad_drives_match_dense_path():
    rng = random.Random(20260923)
    for _ in range(96):
        # Always include a pad drive so differential checking cannot silently
        # lose an ownership violation when a later HALT or fault releases it.
        words = [0x1000 | rng.randrange(16), 0xB000 | rng.randrange(1, 16),
                 rng.choice((0xE000, 0xE001, 0xE002))]
        for _ in range(37):
            op = rng.randrange(16)
            args = {
                0: lambda: rng.choice((0, 1, 4095)), 1: lambda: rng.randrange(16),
                2: lambda: rng.choice((0, 1, 31, 32, 33, 255, 256, 4095)),
                3: lambda: rng.randrange(64),
                4: lambda: rng.choice((rng.randrange(256), 0x100, 0x300)),
                5: lambda: rng.randrange(16), 6: lambda: rng.randrange(1, 9),
                7: lambda: rng.randrange(40), 8: lambda: rng.randrange(8),
                9: lambda: rng.randrange(8), 10: lambda: rng.randrange(256),
                11: lambda: rng.randrange(16), 12: lambda: rng.randrange(512),
                13: lambda: 0, 14: lambda: rng.randrange(3),
                15: lambda: rng.randrange(16),
            }
            words.append(op << 12 | args[op]())
        words.append(0)
        for _ in range(8):
            case = UartCase(rng.randrange(256),
                            rng.choice((95, 96, 97, 255, 256, 511, 512, 513, 1025)),
                            rng.choice((0, 1, 3124, 3125, 3126, 49999, rng.randrange(50000))),
                            rng.choice((0, 64)))
            result = _assert_accelerated_matches_dense(words, case)
            assert not result["ownership_ok"]


def test_acceleration_skips_real_idle_work_without_changing_maximum_period_result(monkeypatch):
    import tools.program_timing as timing

    counts = {"dense": 0, "fast": 0}
    active = "dense"

    class CountedMachine(ProgramMachine):
        def step(self, raw):
            counts[active] += 1
            super().step(raw)

    monkeypatch.setattr(timing, "ProgramMachine", CountedMachine)
    words = [0xEFFF, 0x8000, 0x9000, 0xD000]
    case = UartCase(0x55, 65536, 49999, 64)
    dense = run_uart_case(words, case, accelerated=False)
    active = "fast"
    fast = run_uart_case(words, case, accelerated=True)
    assert fast == dense
    assert counts["dense"] > 40000
    assert counts["fast"] < 100
