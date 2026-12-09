# SPDX-License-Identifier: Apache-2.0
"""Current byte-operation build checks on public ports, in RTL and gates."""
import os
import cocotb
from cocotb.triggers import RisingEdge, Timer
from cocotb.utils import get_sim_time

from build_clock import check_edges
from test_flex_submission import Link


@cocotb.test()
async def byte_operations_and_clock_contract(dut):
    link = Link(dut)
    expected = 20_000 if os.environ.get("HARDWARE_PROFILE") == "flex-quad-wide-v1" else 25_000
    assert link.period_ps == expected, f"Expected a {expected} ps clock for this profile"

    async def observe_clock():
        edges = []
        for _ in range(8):
            await RisingEdge(dut.clk)
            edges.append(int(get_sim_time(unit='ps')))
        return edges

    observation = cocotb.start_soon(observe_clock())
    await Timer(1, unit='ps')
    start = int(get_sim_time(unit='ps'))
    await link.cycle(8)
    edges = await observation
    measured = check_edges(edges, start, int(get_sim_time(unit='ps')), link.period_ps)
    dut._log.info('BUSCRAFT_CLOCK_OBSERVED period_ps=%d edges=%d', measured['period_ps'], measured['edges'])
    await link.reset()

    # A5 -> MSB CRC step(07):4D -> reflected step(8C):AA -> RX.
    # ACC=39; ADD RX gives E3; XOR RX gives49. Observe all eight TX bits.
    program = [0x44A5, 0x4707, 0x488C, 0x4A00, 0x4439, 0x4600, 0x4500, 0x4900, 0xB001]
    program += [word for _ in range(8) for word in (0x5000, 0xD000)] + [0x0000]
    for engine in (0, 1):
        await link.load(engine, program)
        await link.command(engine, 3, 1)
        await link.cycle(16)
        observed = 0
        for index in range(8):
            assert await link.status(engine) == 2
            value, enabled = link.pins(engine)
            assert enabled == 1
            observed |= (value & 1) << index
            await link.command(engine, 3, 5)
            await link.cycle(4)
        assert observed == 0x49
        assert await link.status(engine) == 1
        assert link.pins(engine)[1] == 0
