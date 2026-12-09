# SPDX-License-Identifier: Apache-2.0
"""Five directed current-top cases, each on both engines via public ports.

Select this supplement explicitly. It does not change the default five-case
RTL/gate suite or claim exhaustive ISA, temporal, routed or physical coverage.
"""

import cocotb

from test_flex_submission import Link


@cocotb.test()
async def wait_4095_has_exact_public_pin_interval(dut):
    link = Link(dut)
    for engine in (0, 1):
        await link.reset()
        # Clear the reset-high output latch before DIR makes the pin driven.
        await link.load(engine, [0x1000, 0xB001, 0x1001, 0x2FFF, 0x1000, 0xD000, 0])
        trace = []
        link.observer = lambda: trace.append(link.pins(engine))
        await link.command(engine, 3, 1)
        await link.cycle(4105)
        link.observer = None
        high = trace.index((1, 1))
        low = trace.index((0, 1), high + 1)
        assert low - high == 4097, (engine, high, low)
        assert all(pins == (1, 1) for pins in trace[high:low])
        assert await link.status(engine) == 2
        dut._log.info("engine %d: WAIT 4095 interval = %d clocks", engine, low - high)


@cocotb.test()
async def limit_zero_clears_an_active_watchdog(dut):
    link = Link(dut)
    for engine in (0, 1):
        await link.reset()
        await link.load(engine, [0xB001, 0x1000, 0xE001, 0xE000, 0xD000, 0])
        await link.command(engine, 3, 1)
        await link.cycle(600)
        assert await link.status(engine) == 2
        assert link.pins(engine) == (0, 1)
        dut._log.info("engine %d: LIMIT 0 remains paused and driven after 600 clocks", engine)


@cocotb.test()
async def skipne_at_127_faults_without_wrapping(dut):
    link = Link(dut)
    for engine in (0, 1):
        # At 126 the outcomes differ: skipping faults at 128; not skipping
        # reaches a valid PAUSE at 127. At 127 both outcomes overflow, so that
        # case alone cannot prove the conditional skip executed correctly.
        for operand, expected_status in ((1, 4), (0, 2)):
            await link.reset()
            words = [0x2000] * 128
            words[:3] = [0xB001, 0x1000, 0xD000]
            words[126:128] = [0xA000 | operand, 0xD000]
            await link.load(engine, words)
            await link.command(engine, 3, 1)
            assert await link.status(engine) == 2
            await link.command(engine, 1, 126)
            await link.command(engine, 3, 7)
            await link.command(engine, 3, 5)
            await link.cycle(5)
            assert await link.status(engine) == expected_status, (engine, operand)
            assert link.pins(engine)[1] == (0 if operand else 1)
        await link.reset()
        words = [0x2000] * 128
        words[:3] = [0xB001, 0x1000, 0xD000]
        words[127] = 0xA001  # RX is zero, so skip to the invalid address 129.
        await link.load(engine, words)
        await link.command(engine, 3, 1)
        assert await link.status(engine) == 2
        await link.command(engine, 1, 127)
        await link.command(engine, 3, 7)
        await link.command(engine, 3, 5)
        await link.cycle(5)
        assert await link.status(engine) == 4
        assert link.pins(engine)[1] == 0
        dut._log.info("engine %d: SKIPNE at 127 faults and releases outputs", engine)


@cocotb.test()
async def unwritten_final_word_faults_and_releases_outputs(dut):
    link = Link(dut)
    for engine in (0, 1):
        await link.reset()
        # CLEAR invalidates words without erasing RAM. An ignored valid bit
        # must execute harmless stale PAUSE, not another faulting opcode.
        await link.load(engine, [0] * 127 + [0xD000])
        await link.load(engine, [0xB001, 0x1000, 0x307F])
        await link.command(engine, 3, 1)
        await link.cycle(8)
        assert await link.status(engine) == 4
        assert link.pins(engine)[1] == 0
        dut._log.info("engine %d: unwritten word 127 faults and releases outputs", engine)


@cocotb.test()
async def rejected_paused_word_write_preserves_original_instruction(dut):
    link = Link(dut)
    for engine in (0, 1):
        await link.reset()
        await link.load(engine, [0xB001, 0x1000, 0xD000, 0x1001, 0x2003, 0])
        await link.command(engine, 0, 3)  # Address the SET instruction while stopped.
        await link.command(engine, 3, 1)
        assert await link.status(engine) == 2
        await link.word(engine, 0)  # A HALT must not replace the SET during PAUSE.
        assert await link.status(engine) == 10
        assert link.pins(engine) == (0, 1)
        await link.command(engine, 3, 0)  # Clear the sticky loader error via STOP.
        await link.command(engine, 3, 1)
        assert await link.status(engine) == 2
        trace = []
        link.observer = lambda: trace.append(link.pins(engine))
        await link.command(engine, 3, 5)
        await link.cycle(12)
        link.observer = None
        assert (1, 1) in trace, "rejected write changed the original SET instruction"
        assert await link.status(engine) == 1
        assert link.pins(engine)[1] == 0
        dut._log.info("engine %d: paused word write rejected; original SET survives restart", engine)
