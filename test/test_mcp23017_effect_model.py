"""Effect-boundary and freshness tests for the bounded diagnostic-read model."""

import pytest

from experiments.mcp23017_effect_model import (
    GPIO, INTCAP, INTF, NONCLEARING_MOCK, READ_CLEARS_IRQ,
    Mcp23017Session, SessionError, StaleProposalError,
)


def emit_byte(session, grant, cycle, *, commit=True):
    session.launch_byte(grant, cycle)
    for index in range(8):
        session.observed_data_bit(grant, (grant.value >> (7 - index)) & 1,
                                  cycle + 2 * index + 1)
    edge_cycle = cycle + 16
    session.observe_terminal_edge(grant, edge_cycle, "falling")
    if commit:
        session.commit_byte(grant, edge_cycle, session.byte_index)
    return edge_cycle


def read_word(session, register, cycle, selected=None):
    session.begin_read(register, cycle)
    value = 0
    for index in range(2):
        proposal = session.prepare_byte(cycle + 1)
        choice = selected if proposal.divergent else None
        grant = session.authorize(proposal, choice, cycle + 2)
        value |= grant.value << (8 * index)
        cycle = emit_byte(session, grant, cycle + 3)
    session.finish_read(cycle)
    return value, cycle


def pending_session(**kwargs):
    session = Mcp23017Session(**kwargs)
    session.observe_input(1, 1)
    session.begin_read(INTCAP, 2)
    return session


def test_equal_data_stops_before_interrupt_consumption():
    session = pending_session()
    proposal = session.prepare_byte(3)
    assert not proposal.data_divergent
    assert proposal.effect_divergent and proposal.divergent
    effects = dict(proposal.candidates)
    assert effects[READ_CLEARS_IRQ].response == effects[NONCLEARING_MOCK].response == 1
    assert effects[READ_CLEARS_IRQ].consumed_event == 1
    assert effects[NONCLEARING_MOCK].consumed_event is None
    assert session.irq_pending
    with pytest.raises(SessionError, match="requires an active"):
        session.authorize(proposal, None, 4)
    grant = session.authorize(proposal, READ_CLEARS_IRQ, 4)
    assert session.selected is None and session.irq_pending
    emit_byte(session, grant, 5, commit=False)
    assert session.irq_pending
    effect = session.commit_byte(grant, 21, 0)
    assert effect.irq_before and not effect.irq_after
    assert not session.irq_pending
    assert session.selected == READ_CLEARS_IRQ
    assert session.retired == (NONCLEARING_MOCK,)


@pytest.mark.parametrize("personality,expected_irq", [(READ_CLEARS_IRQ, False), (NONCLEARING_MOCK, True)])
def test_selected_continuation_matches_capable_fixed_baseline(personality, expected_irq):
    sessions = [Mcp23017Session(), Mcp23017Session((personality,))]
    results = []
    for session in sessions:
        session.observe_input(1, 1)
        before, cycle = read_word(session, INTF, 2, personality)
        captured, cycle = read_word(session, INTCAP, cycle + 1, personality)
        after, cycle = read_word(session, INTF, cycle + 1, personality)
        results.append((before, captured, after, session.irq_pending,
                        tuple((item.cycle, item.effect) for item in session.commits)))
    assert results[0] == results[1]
    assert results[0][:4] == (1, 1, int(expected_irq), expected_irq)


def test_new_event_during_hold_rejects_proposal_even_with_equal_capture_data():
    session = pending_session()
    proposal = session.prepare_byte(3)
    # Capture remains the first value (1), despite two subsequent changes.
    session.observe_input(0, 4)
    session.observe_input(1, 5)
    with pytest.raises(StaleProposalError, match="generation"):
        session.authorize(proposal, READ_CLEARS_IRQ, 6)
    fresh = session.prepare_byte(7)
    assert proposal.candidates == fresh.candidates
    assert proposal.event_generation == 1 and fresh.event_generation == 3
    grant = session.authorize(fresh, READ_CLEARS_IRQ, 8)
    emit_byte(session, grant, 9)
    assert not session.irq_pending


@pytest.mark.parametrize("personality", [READ_CLEARS_IRQ, NONCLEARING_MOCK])
def test_staged_grant_invalidated_for_paired_and_fixed_models(personality):
    for names in ((READ_CLEARS_IRQ, NONCLEARING_MOCK), (personality,)):
        session = pending_session(personalities=names)
        proposal = session.prepare_byte(3)
        grant = session.authorize(proposal, personality, 4)
        session.observe_input(0, 5)
        session.observe_input(1, 6)
        with pytest.raises(StaleProposalError, match="generation"):
            session.launch_byte(grant, 7)
        assert session.irq_pending and not session.commits
        session.discard_pending(8)
        fresh = session.prepare_byte(9)
        chosen = session.authorize(fresh, personality, 10)
        emit_byte(session, chosen, 11)
        assert session.irq_pending == (personality == NONCLEARING_MOCK)


def test_premature_wrong_port_and_delayed_host_commits_do_not_consume_irq():
    session = pending_session()
    grant = session.authorize(session.prepare_byte(3), READ_CLEARS_IRQ, 4)
    with pytest.raises(SessionError, match="byte-terminal"):
        session.commit_byte(grant, 5, 0)
    session.launch_byte(grant, 6)
    for index in range(7):
        session.observed_data_bit(grant, 0, 7 + 2 * index)
    with pytest.raises(SessionError, match="eight sampled"):
        session.observe_terminal_edge(grant, 20, "falling")
    session.observed_data_bit(grant, 1, 21)
    with pytest.raises(SessionError, match="wrong edge"):
        session.observe_terminal_edge(grant, 22, "rising")
    session.observe_terminal_edge(grant, 22, "falling")
    with pytest.raises(SessionError, match="different port"):
        session.commit_byte(grant, 22, 1)
    with pytest.raises(SessionError, match="observed byte-terminal"):
        session.commit_byte(grant, 23, 0)
    assert session.irq_pending and not session.commits
    session.abort("missed boundary", 23)
    with pytest.raises(SessionError, match="aborted"):
        session.prepare_byte(24)


def test_b_byte_never_clears_a_irq_and_reads_require_both_bytes():
    session = Mcp23017Session((READ_CLEARS_IRQ,))
    session.begin_read(INTCAP, 1)
    grant = session.authorize(session.prepare_byte(2), None, 3)
    cycle = emit_byte(session, grant, 4)
    with pytest.raises(SessionError, match="both port bytes"):
        session.finish_read(cycle)
    session.observe_input(1, cycle + 1)
    proposal = session.prepare_byte(cycle + 2)
    effect = proposal.candidates[0][1]
    assert effect.response == 0 and effect.irq_before and effect.irq_after
    assert effect.consumed_event is None and effect.boundary.byte_index == 1
    grant = session.authorize(proposal, None, cycle + 3)
    cycle = emit_byte(session, grant, cycle + 4)
    session.finish_read(cycle)
    assert session.irq_pending


def test_hold_expiry_applies_without_input_events():
    session = pending_session(max_hold_cycles=20)
    proposal = session.prepare_byte(3)
    session.advance(23)
    with pytest.raises(StaleProposalError, match="expired"):
        session.authorize(proposal, READ_CLEARS_IRQ, 23)
    assert session.irq_pending
    with pytest.raises(SessionError, match="backwards"):
        session.prepare_byte(22)


def test_wrong_or_reused_grant_and_unobserved_data_are_rejected():
    session = pending_session()
    foreign = pending_session()
    grant = session.authorize(session.prepare_byte(3), READ_CLEARS_IRQ, 4)
    other = foreign.authorize(foreign.prepare_byte(3), READ_CLEARS_IRQ, 4)
    with pytest.raises(StaleProposalError, match="this byte"):
        session.launch_byte(other, 5)
    session.launch_byte(grant, 5)
    with pytest.raises(SessionError, match="differs from staged"):
        session.observed_data_bit(grant, 1, 6)
    for index in range(8):
        session.observed_data_bit(grant, (grant.value >> (7 - index)) & 1, 7 + 2 * index)
    session.observe_terminal_edge(grant, 22, "falling")
    session.commit_byte(grant, 22, 0)
    with pytest.raises(StaleProposalError, match="consumed"):
        session.commit_byte(grant, 22, 0)


def test_no_event_capture_and_gpio_are_agreed_and_non_destructive():
    session = Mcp23017Session()
    capture, cycle = read_word(session, INTCAP, 1)
    gpio, cycle = read_word(session, GPIO, cycle + 1)
    assert capture == gpio == 0
    assert not session.irq_pending
    assert session.first_effect_divergence is None and session.selected is None
    assert all(item.basis == "agreed" for item in session.commits)


def test_gpio_read_has_same_scoped_clear_effect_as_capture():
    session = Mcp23017Session()
    session.observe_input(1, 1)
    value, _ = read_word(session, GPIO, 2, READ_CLEARS_IRQ)
    assert value == 1 and not session.irq_pending
    assert session.first_effect_divergence.candidates[0][1].boundary.register == GPIO


def test_unchanged_input_level_does_not_create_an_event_or_invalidate_grant():
    session = pending_session()
    proposal = session.prepare_byte(3)
    assert not session.observe_input(1, 4)
    assert session.event_generation == 1
    grant = session.authorize(proposal, READ_CLEARS_IRQ, 5)
    emit_byte(session, grant, 6)
    assert not session.irq_pending


def test_event_after_launch_requires_abort_and_cannot_reselect():
    session = pending_session()
    grant = session.authorize(session.prepare_byte(3), READ_CLEARS_IRQ, 4)
    session.launch_byte(grant, 5)
    session.observe_input(0, 6)
    with pytest.raises(StaleProposalError, match="generation"):
        session.observed_data_bit(grant, 0, 7)
    with pytest.raises(SessionError, match="requires abort"):
        session.discard_pending(8)
    session.abort("input changed during emitted byte", 9)
    assert session.irq_pending and not session.commits


def test_retired_alternative_cannot_be_selected_for_second_port():
    session = pending_session()
    grant = session.authorize(session.prepare_byte(3), READ_CLEARS_IRQ, 4)
    cycle = emit_byte(session, grant, 5)
    proposal = session.prepare_byte(cycle + 1)
    with pytest.raises(SessionError, match="retired personality"):
        session.authorize(proposal, NONCLEARING_MOCK, cycle + 2)
    grant = session.authorize(proposal, None, cycle + 3)
    cycle = emit_byte(session, grant, cycle + 4)
    session.finish_read(cycle)
    assert not session.irq_pending and session.selected == READ_CLEARS_IRQ


def test_configuration_reads_and_scope_rejections_are_explicit():
    session = Mcp23017Session()
    directions, cycle = read_word(session, 0x00, 1)
    enabled, cycle = read_word(session, 0x04, cycle + 1)
    assert directions == 0xFFFF and enabled == 1
    with pytest.raises(SessionError, match="even BANK=0"):
        session.begin_read(0x11, cycle + 1)
    with pytest.raises(ValueError, match="final data falling"):
        Mcp23017Session(terminal_edge="rising")
