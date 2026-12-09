# SPDX-License-Identifier: Apache-2.0
"""Public-port routed-pin smoke cases shared by submission RTL and gate tests."""
import cocotb
from cocotb.triggers import Timer
from test_flex_submission import Link


async def read_routes(link, engine):
    result = []
    for logical in range(4):
        await link.frame(engine, 3, logical + 2)
        result.append((int(link.dut.uo_out.value) >> 1) & 15)
    return result


async def configure(link, engine, mapping, mask):
    for logical, physical in enumerate(mapping):
        await link.command(engine, 1, physical | (((mask >> logical) & 1) << 3))
        await link.command(engine, 3, 0x10 + logical)
    await link.command(engine, 3, 0x14)


@cocotb.test()
async def routes_permissions_and_conflict_preserve_peer(dut):
    link = Link(dut)
    await link.reset()
    assert await read_routes(link, 0) == [8, 9, 10, 11]
    assert await read_routes(link, 1) == [12, 13, 14, 15]
    # Release peer reservations; both engines observe pin6, only engine0 owns it.
    await configure(link, 1, (6, 1, 2, 3), 0)
    await configure(link, 0, (6, 1, 2, 3), 1)
    assert await read_routes(link, 0) == [14, 1, 2, 3]
    await link.load(0, [0xB00F, 0x100F, 0xD000, 0])
    await link.command(0, 3, 1)
    await link.cycle(8)
    assert await link.status(0) == 2
    assert int(dut.uio_oe.value) == 64 and int(dut.uio_out.value) == 64
    # PAUSE is still running: remapping is rejected without changing active map.
    await configure(link, 0, (7, 1, 2, 3), 1)
    assert await link.status(0) == 10
    assert await read_routes(link, 0) == [14, 1, 2, 3]
    await link.command(0, 3, 0)
    assert await read_routes(link, 0) == [14, 1, 2, 3]
    await link.load(0, [0xB001, 0x1000, 0x2002, 0x1001, 0x2002, 0x3001])
    await link.command(0, 3, 1)
    observed = []
    link.observer = lambda: observed.append((int(dut.uio_out.value), int(dut.uio_oe.value)))
    await configure(link, 1, (6, 1, 2, 3), 1)  # Cannot steal peer's running output.
    assert await link.status(1) == 8
    assert await read_routes(link, 1) == [6, 1, 2, 3]
    await link.cycle(64)
    link.observer = None
    assert all(direction == 64 and value in (0, 64) for value, direction in observed)
    assert len(set(value for value, _ in observed)) == 2
    assert await link.status(0) == 0


@cocotb.test()
async def stopped_clock_reset_restores_default_routes(dut):
    link = Link(dut)
    await link.reset()
    await configure(link, 1, (2, 5, 0, 7), 0)
    await configure(link, 0, (6, 1, 4, 3), 5)
    assert await read_routes(link, 0) == [14, 1, 12, 3]
    await link.load(0, [0xB00F, 0x100F, 0xD000, 0])
    await link.command(0, 3, 1)
    await link.cycle(8)
    assert int(dut.uio_oe.value) == 80
    dut.clk.value = 0
    dut.rst_n.value = 0
    await Timer(7, unit='ns')
    assert int(dut.uio_oe.value) == 0
    dut.ui_in.value = 0
    link.request = 0
    dut.rst_n.value = 1
    await Timer(20, unit='ns')
    assert int(dut.uio_oe.value) == 0
    await link.cycle(5)
    assert await read_routes(link, 0) == [8, 9, 10, 11]
    assert await read_routes(link, 1) == [12, 13, 14, 15]
    await link.command(0, 3, 1)
    assert await link.status(0) == 4  # Reset invalidates loaded firmware too.
