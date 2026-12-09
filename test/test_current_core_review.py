# SPDX-License-Identifier: Apache-2.0
"""Nine public-port regressions for review mutants of the current flex-v3 core.

These are functional RTL checks, not pad/electrical qualification. Each named
case has a paired source mutation in current_core_mutations.json.
"""
import cocotb
from test_flex_submission import Link
from test_routing_submission import configure, read_routes
from test_identity_submission import snapshot


async def read_diagnostic(link, engine):
    value = 0
    for index in range(4):
        await link.frame(engine, 3, 6 + index)
        value |= ((int(link.dut.uo_out.value) >> 1) & 15) << (4 * index)
    await link.frame(engine, 3, 10)
    return value, (int(link.dut.uo_out.value) >> 1) & 15


@cocotb.test()
async def pc_fallthrough_127_faults_without_wrap(dut):
    link = Link(dut)
    await link.reset()
    for engine in (0, 1):
        words = [0x1001] * 128
        words[:2] = [0xB001, 0x307F]
        await link.load(engine, words)
        await link.command(engine, 3, 1)
        await link.cycle(12)
        assert await link.status(engine) == 4
        assert link.pins(engine)[1] == 0


@cocotb.test()
async def jpin_uses_high_target_bit(dut):
    link = Link(dut)
    await link.reset()
    for engine in (0, 1):
        words = [0] * 102
        words[0] = 0xC324  # P0 high -> 100, not 36.
        words[100] = 0xD000
        await link.load(engine, words)
        await link.command(engine, 3, 1)
        await link.cycle(8)
        assert await link.status(engine) == 2


@cocotb.test()
async def start_after_fault_executes_fresh_entry(dut):
    link = Link(dut)
    await link.reset()
    for engine in (0, 1):
        dut.uio_in.value = 0
        await link.load(engine, [0xB001, 0x8004, 1])
        await link.command(engine, 3, 1)
        await link.cycle(8)
        assert await link.status(engine) == 0
        dut.uio_in.value = 255
        await link.cycle(8)
        assert await link.status(engine) == 4
        assert link.pins(engine)[1] == 0
        dut.uio_in.value = 0
        await link.cycle(4)
        # No STOP, CLEAR, reload or stale-fault-only assertion hides this path.
        await link.command(engine, 3, 1)
        await link.cycle(8)
        assert await link.status(engine) == 0
        assert link.pins(engine)[1] == 1
        await link.command(engine, 3, 0)


@cocotb.test()
async def watchdog_expires_while_paused(dut):
    link = Link(dut)
    await link.reset()
    for engine in (0, 1):
        await link.load(engine, [0xB001, 0xE001, 0xD000, 0])
        await link.command(engine, 3, 1)
        await link.cycle(8)
        assert await link.status(engine) == 2
        assert link.pins(engine)[1] == 1
        await link.cycle(260)
        assert await link.status(engine) == 4
        assert link.pins(engine)[1] == 0


@cocotb.test()
async def diagnostic_invalidates_on_state_change(dut):
    link = Link(dut)
    await link.reset()
    for engine in (0, 1):
        await link.load(engine, [0x2100, 0])
        await link.command(engine, 3, 1)
        assert await snapshot(link, engine, 0x20) == (0xBCF1, 3)
        await link.cycle(300)
        assert await link.status(engine) == 1
        assert await read_diagnostic(link, engine) == (0, 0)


@cocotb.test()
async def diagnostic_invalidates_on_nonread_frame(dut):
    link = Link(dut)
    await link.reset()
    for engine in (0, 1):
        for transport in (0, 1, 2):
            assert await snapshot(link, engine, 0x20) == (0xBCF1, 3)
            await link.frame(engine, transport, 0)
            assert await read_diagnostic(link, engine) == (0, 0)
        await link.command(engine, 3, 0)


@cocotb.test()
async def clear_masks_nonzero_program_readback(dut):
    link = Link(dut)
    await link.reset()
    for engine in (0, 1):
        await link.load(engine, [0xBEEF])
        await link.command(engine, 0, 0)
        assert await snapshot(link, engine, 0x26) == (0xBEEF, 3)
        await link.command(engine, 3, 2)
        assert await snapshot(link, engine, 0x26) == (0, 2)


@cocotb.test()
async def duplicate_self_output_ownership_is_rejected(dut):
    link = Link(dut)
    await link.reset()
    for engine in (0, 1):
        before = await read_routes(link, engine)
        # Two writable logical pins mapped to this engine's own physical pin.
        own = 4 * engine
        await configure(link, engine, (own, own, own + 2, own + 3), 3)
        assert await link.status(engine) == 8
        assert await read_routes(link, engine) == before
        await link.command(engine, 3, 0)


@cocotb.test()
async def enable_low_stops_execution_until_new_start(dut):
    link = Link(dut)
    await link.reset()
    for engine in (0, 1):
        await link.load(engine, [0xB001, 0x1001, 0x3001])
        await link.command(engine, 3, 1)
    await link.cycle(8)
    assert int(dut.uio_oe.value) == 0x11
    dut.ena.value = 0
    await link.cycle(8)
    assert int(dut.uio_oe.value) == 0
    dut.ena.value = 1
    await link.cycle(8)
    for engine in (0, 1):
        assert await link.status(engine) == 0
        assert link.pins(engine)[1] == 0
        await link.command(engine, 3, 1)
        await link.cycle(8)
        assert link.pins(engine)[1] == 1
