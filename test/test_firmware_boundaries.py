# SPDX-License-Identifier: Apache-2.0
"""Current-RTL public-port budget and released-SO boundary checks, no hardware.

The ideal digital pull-up/down choices deliberately expose the electrical
assumption; they neither model resistors nor qualify physical boards.
"""
import cocotb
from test_flex_submission import Link
from tools.protocol_program import spi_master_program, i2c_read_program, i2c_write_program
from tools.reply_sequence import HEALTHY_FAULT_RECOVERY, reply_sequence_program, timing_contract


async def read_rx(link):
    await link.command(0, 3, 3)
    await link.frame(0, 3, 0)
    low = (int(link.dut.uo_out.value) >> 1) & 15
    await link.command(0, 3, 4)
    await link.frame(0, 3, 0)
    return low | (((int(link.dut.uo_out.value) >> 1) & 15) << 4)


@cocotb.test()
async def generated_spi_budget_finishes_and_allows_readback(dut):
    link = Link(dut)
    await link.reset()
    for half, watchdog in ((20, 256), (3839, 256), (4097, 274)):
        await link.load(0, spi_master_program(0xA5, half, watchdog, 'flex-v3'))
        await link.command(0, 3, 1)
        await link.cycle(17 * half + 4)
        assert await link.status(0) == 2
        assert await read_rx(link) == 255
        assert await link.status(0) == 2
        await link.command(0, 3, 0)


@cocotb.test()
async def generated_i2c_budget_finishes_without_stretch(dut):
    link = Link(dut)
    await link.reset()
    started = False

    def ideal_target():
        nonlocal started
        oe = int(dut.uio_oe.value)
        if oe & 1:
            started = True
        # Ideal zero-delay open-drain bus and always-ACK/zero-data target.
        # It does not establish I2C electrical or arbitrary-stretch compliance.
        level = (~oe) & 255
        if started:
            level &= ~1
        dut.uio_in.value = level

    for operation in ('write', 'read'):
        for half, watchdog in ((100, 256), (1627, 256), (4096, 642)):
            started = False
            dut.uio_in.value = 255
            words = (i2c_write_program(0x50, 0xA5, half, watchdog, 'flex-v3')
                     if operation == 'write' else i2c_read_program(0x50, half, watchdog, 'flex-v3'))
            await link.load(0, words)
            link.observer = ideal_target
            await link.command(0, 3, 1)
            await link.cycle(40 * half + 160)
            assert await link.status(0) == 2, (operation, half)
            assert await read_rx(link) == 0
            assert await link.status(0) == 2
            link.observer = None
            await link.command(0, 3, 0)


class Sensor:
    def __init__(self, link, bias):
        self.link = link
        self.bias = bias
        self.ext = 0xFC | bias  # CS high, SCLK low; SO ideal bias.
        self.link.dut.uio_in.value = self.ext

    def set(self, pin, high):
        self.ext = (self.ext & ~(1 << pin)) | (int(high) << pin)
        self.link.dut.uio_in.value = self.ext

    def sample(self):
        oe = int(self.link.dut.uio_oe.value) & 1
        return int(self.link.dut.uio_out.value) & 1 if oe else self.bias, bool(oe)

    async def read(self, half, *, interrupt=None, index=9, watchdog=128):
        self.set(1, 0)
        self.set(2, 0)
        await self.link.cycle(half)
        word, driven = 0, []
        for bit in range(32):
            if bit == index and interrupt:
                if interrupt == 'timeout':
                    await self.link.cycle(watchdog * 256 + 32)
                    assert await self.link.status(0) == 4
                elif interrupt in ('stop', 'restart'):
                    await self.link.command(0, 3, 0)
                    if interrupt == 'restart':
                        await self.link.command(0, 3, 1)
                else:
                    raise ValueError(interrupt)
            value, enable = self.sample()
            word = (word << 1) | value
            driven.append(enable)
            self.set(1, 1)
            await self.link.cycle(half)
            # The last falling edge is optional; this keeps rise-to-CS <= half.
            if bit != 31:
                self.set(1, 0)
                await self.link.cycle(half)
        self.set(2, 1)
        self.set(1, 0)
        await self.link.cycle(half)
        return word, driven


@cocotb.test()
async def reply_sequence_maximum_phase_contract(dut):
    link = Link(dut)
    for clock in (20, 40):
        link.period_ps = 1_000_000 // clock
        await link.reset()
        contract = timing_contract(clock)
        spi = Sensor(link, 1)
        await link.load(0, reply_sequence_program(clock_mhz=clock).words)
        await link.command(0, 3, 1)
        await link.cycle(contract['minimum_cs_high_clocks'])
        half = contract['maximum_spi_half_clocks']
        assert 64 * half <= contract['maximum_cs_low_clocks']
        for expected in HEALTHY_FAULT_RECOVERY:
            word, driven = await spi.read(half)
            assert word == expected
            assert all(driven)
            assert await link.status(0) == 0
        assert int(dut.uio_oe.value) == 0


@cocotb.test()
async def released_so_bias_is_not_universal_fault_detection(dut):
    link = Link(dut)
    await link.reset()
    half = 128
    for bias in (0, 1):
        spi = Sensor(link, bias)
        await link.load(0, reply_sequence_program().words)
        await link.command(0, 3, 1)
        await link.cycle(half)
        assert (await spi.read(half))[0] == HEALTHY_FAULT_RECOVERY[0]
        word, driven = await spi.read(half, interrupt='timeout', index=9)
        assert all(driven[:9]) and not any(driven[9:])
        assert word == (0x01FFFFFF if bias else 0x01800000)
        assert bool(word & (1 << 16)) == bool(bias)
        later, driven = await spi.read(half)
        assert later == (0xFFFFFFFF if bias else 0)
        assert not any(driven)
        assert await link.status(0) == 4  # CS alone never recovers expiry.
        await link.command(0, 3, 1)  # Public START, without STOP or reload.
        await link.cycle(half)
        assert (await spi.read(half))[0] == HEALTHY_FAULT_RECOVERY[0]
    # A high suffix after the already transmitted D16 fault flag cannot change
    # that flag. Both host STOP and STOP/START mid-frame leave a plausible word.
    for interrupt in ('stop', 'restart', 'timeout'):
        spi = Sensor(link, 1)
        await link.load(0, reply_sequence_program().words)
        await link.command(0, 3, 1)
        await link.cycle(half)
        word, driven = await spi.read(half, interrupt=interrupt, index=20)
        assert word == 0x01941FFF
        assert all(driven[:20]) and not any(driven[20:])
        assert word & (1 << 16) == 0
        assert (word >> 18) * 250 == 25250
        dut._log.info('RELEASE_BOUNDARY cause=%s bias=high word=%08x D16=0 temp_mc=25250', interrupt, word)
