"""Profile isolation and candidate branch/capacity semantics without simulation."""
import pytest
from tools import protocol_program as p
from tools.program_timing import ProgramMachine
from tools.uart_program import uart_program
from tools.check_program_timing import analyze, validate_bundle


@pytest.mark.parametrize('candidate', ['flex-v2', 'flex-v3'])
def test_old_programs_unchanged_and_bad_profile_rejected(candidate):
    for generate, args in ((p.uart_rx_program, (16,)), (p.spi_master_program, (166,)),
                           (p.spi_target_program, ()), (p.i2c_read_program, (32,)),
                           (p.i2c_write_program, (32, 166)), (p.breakpoint_swd_program, (32,))):
        old, new = generate(*args), generate(*args, profile=candidate)
        assert old == new
        with pytest.raises(ValueError):
            generate(*args, profile='unknown')
    for address in range(64):
        assert p.jump(address) == p.jump(address, candidate)
        assert p.loop(address) == p.loop(address, candidate)
        for pin in range(4):
            for level in range(2):
                assert p.jump_pin(pin, level, address) == p.jump_pin(pin, level, address, candidate)


def test_candidate_capacity_does_not_change_default():
    assert len(uart_program(range(14), 16, 'flex-v2')) == 128
    with pytest.raises(ValueError):
        uart_program(range(15), 16, 'flex-v2')
    with pytest.raises(ValueError):
        uart_program(range(7), 16)
    assembly = p.Assembler('flex-v2')
    assembly.branch('jpin', 'end', 3, 1)
    assembly.emit(*([p.wait(0)] * 126))
    assembly.label('end'); assembly.emit(p.pause())
    # The deliberate boundary PAUSE needs a host PC change before RESUME;
    # ordinary RESUME would fetch unwritten address 128, not wrap to zero.
    words = assembly.finish(allow_terminal_pause=True).words
    assert len(words) == 128 and words[0] == 0xC3FF
    with pytest.raises(ValueError):
        ProgramMachine(words)
    for profile in ('legacy-v1', 'flex-v2'):
        with pytest.raises(ValueError):
            ProgramMachine([0xC400], profile=profile)
        with pytest.raises(ValueError):
            p.jump(True, profile)


def test_high_jpin_target_is_separate_from_pin_and_level():
    for pin in range(4):
        for level in range(2):
            core = ProgramMachine([p.jump_pin(pin, level, 127, 'flex-v2')],
                                  initial_inputs=15 if level else 0, profile='flex-v2')
            core.step(15 if level else 0)
            assert core.pc == 127
            core.step(15)
            assert core.fault  # valid target but unwritten instruction


def test_contract_binds_profile_and_engine():
    contract = dict(schema_version=1, name='explicit candidate', protocol='uart_rx',
        program=p.uart_rx_program(16, profile='flex-v2'), commands=[166],
        timing=dict(bit_period_units=[256], end_guard_clocks=64),
        model='ideal_two_stage_common_phase', hardware_profile='flex-v2', engine=1)
    _, bundle = analyze(contract)
    validate_bundle(bundle)
    contract['engine'] = 2
    with pytest.raises(ValueError):
        analyze(contract)
    contract['engine'] = 1; contract['hardware_profile'] = 'legacy-v1'
    with pytest.raises(ValueError):
        analyze(contract)


def routed_contract(protocol='uart_rx', engine=0, writable_mask=None):
    from tools.spi_timing_program import spi_timing_program
    return dict(schema_version=1, name='routed timing', protocol=protocol,
        program=(p.uart_rx_program(16, profile='flex-v3') if protocol == 'uart_rx'
                 else spi_timing_program('early_reply', profile='flex-v3').words),
        commands=[166], model='ideal_two_stage_common_phase',
        hardware_profile='flex-v3', engine=engine, pin_mapping=[6, 1, 4, 3],
        writable_mask=(0 if protocol == 'uart_rx' else 2) if writable_mask is None else writable_mask,
        timing=(dict(bit_period_units=[256], end_guard_clocks=64) if protocol == 'uart_rx'
                else dict(high_clocks=[12], low_clocks=[12], setup_clocks=1, hold_clocks=1)))


@pytest.mark.parametrize('engine', [0, 1])
@pytest.mark.parametrize('protocol', ['uart_rx', 'spi_echo'])
def test_routed_contract_binds_mapping_mask_and_unchanged_isa(protocol, engine):
    import copy
    contract = routed_contract(protocol, engine)
    summary, bundle = analyze(contract)
    assert summary['contract_satisfied']
    validate_bundle(bundle)
    for field, value in [('pin_mapping', [0, 1, 2, 3]), ('writable_mask', 15)]:
        altered = copy.deepcopy(bundle)
        altered['contract'][field] = value
        with pytest.raises(ValueError, match='does not match'):
            validate_bundle(altered)
    for profile in ('flex-v2', 'flex-v3'):
        assert len(uart_program(range(14), 16, profile)) == 128
        core = ProgramMachine([p.jump_pin(3, 1, 127, profile)], profile=profile)
        core.step(15)
        assert core.pc == 127
    assert uart_program(range(14), 16, 'flex-v2') == uart_program(range(14), 16, 'flex-v3')


@pytest.mark.parametrize('changes', [
    dict(hardware_profile='legacy-v1'), dict(hardware_profile='flex-v2'),
    dict(engine=2), dict(pin_mapping=[0, 1, 2]), dict(pin_mapping=[0, 1, 2, 8]),
    dict(pin_mapping=[0, 1, 2, True]), dict(pin_mapping=[0, 0, 2, 3]),
    dict(pin_mapping=None), dict(writable_mask=None), dict(writable_mask=16), dict(writable_mask=True),
])
def test_routed_timing_rejects_unsupported_or_ambiguous_contract(changes):
    contract = routed_contract()
    contract.update(changes)
    with pytest.raises(ValueError):
        analyze(contract)


def test_routed_timing_requires_explicit_route_and_permissions():
    for field in ('pin_mapping', 'writable_mask'):
        contract = routed_contract()
        del contract[field]
        with pytest.raises(ValueError, match='require pin_mapping and writable_mask'):
            analyze(contract)


def test_missing_spi_output_permission_is_a_replayable_counterexample():
    summary, bundle = analyze(routed_contract('spi_echo', writable_mask=0))
    validate_bundle(bundle)
    assert not summary['contract_satisfied']
    assert len(bundle['cases']) == 1
    witness = bundle['cases'][0]
    assert witness['reason'] == 'counterexample'
    assert witness['expected']['response_enabled'] == [False] * 8
    assert witness['expected']['response'] == 255
    assert 'drive' in summary['rows'][0]['counterexample']['violated']


def test_masked_uart_model_acceleration_matches_reference():
    from tools.program_timing import run_uart_case, UartCase
    words = [p.out(0), p.direction(15), p.wait(3), p.in_bit(0), p.pause()]
    case = UartCase(166, 256, 0)
    for mask in (0, 1, 5, 15):
        assert run_uart_case(words, case, profile='flex-v3', writable_mask=mask) == run_uart_case(
            words, case, accelerated=False, profile='flex-v3', writable_mask=mask)
    assert run_uart_case(words, case, profile='flex-v3', writable_mask=0)['ownership_ok']
    assert not run_uart_case(words, case, profile='flex-v3', writable_mask=1)['ownership_ok']
