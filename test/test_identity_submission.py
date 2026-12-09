# SPDX-License-Identifier: Apache-2.0
"""Exercise identity and stored-image validity through public RTL or gate ports."""
import cocotb
from test_flex_submission import Link


async def snapshot(link, engine, command):
    await link.command(engine, 3, command)
    value = 0
    for index in range(4):
        await link.frame(engine, 3, 6 + index)
        value |= ((int(link.dut.uo_out.value) >> 1) & 15) << (4 * index)
    await link.frame(engine, 3, 10)
    return value, (int(link.dut.uo_out.value) >> 1) & 15


@cocotb.test()
async def identify_and_verify_both_program_banks(dut):
    link = Link(dut)
    await link.reset()
    for engine in (0, 1):
        for command, expected in ((0x20, 0xBCF1), (0x21, 0x0100), (0x22, 3),
                                  (0x23, 0x003F), (0x24, 128), (0x25, 4)):
            assert await snapshot(link, engine, command) == (expected, 3)
        # Invalid storage and a valid zero instruction must be distinguishable.
        await link.command(engine, 0, 127)
        assert await snapshot(link, engine, 0x26) == (0, 2)
        words = [((address * 257) ^ (engine * 0xAAAA)) & 0xFFFF for address in range(128)]
        words[127] = 0
        await link.load(engine, words)
        for address, expected in enumerate(words):
            await link.command(engine, 0, address)
            assert await snapshot(link, engine, 0x26) == (expected, 3)
            assert int(dut.uio_oe.value) == 0
        await link.command(engine, 3, 2)  # CLEAR invalidates the old image.
        await link.command(engine, 0, 127)
        assert await snapshot(link, engine, 0x26) == (0, 2)
        await link.load(engine, [0xD000, 0x0000])
        await link.command(engine, 3, 1)
        await link.cycle(4)
        assert await link.status(engine) == 2  # PAUSE is not stopped.
        assert await snapshot(link, engine, 0x20) == (0xBCF1, 3)
        assert await snapshot(link, engine, 0x26) == (0, 0)
        assert await link.status(engine) & 8
        await link.command(engine, 3, 0)
