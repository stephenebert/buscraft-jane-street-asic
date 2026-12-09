# SPDX-License-Identifier: Apache-2.0
"""Submission smoke tests, unchanged between RTL and functional gate replay.

Only public Tiny Tapeout ports are observed or driven. These finite tests do
not model pad loading, metastability, analog behavior or SDF propagation delay.
The comprehensive architecture, protocol and timing suites remain separate.
"""

import os
import cocotb
from cocotb.triggers import Timer
from build_clock import period_ps


class Link:
    """One serialized request owner shared by both engine selectors."""

    def __init__(self, dut):
        self.dut = dut
        self.request = 0
        self.observer = None
        self.period_ps = period_ps(os.environ.get('BUSCRAFT_CLOCK_PERIOD_PS', '50000'))
        dut.clk.value = 0
        dut.ena.value = 1
        dut.rst_n.value = 0
        dut.ui_in.value = 0
        dut.uio_in.value = 255

    async def cycle(self, count=1):
        for _ in range(count):
            self.dut.clk.value = 0
            await Timer(self.period_ps // 2, unit="ps")
            self.dut.clk.value = 1
            await Timer(self.period_ps // 2, unit="ps")
            if self.observer:
                self.observer()
            self.dut.clk.value = 0

    async def reset(self):
        self.observer = None
        self.dut.rst_n.value = 0
        self.dut.ui_in.value = 0
        self.request = 0
        await self.cycle(5)
        self.dut.rst_n.value = 1
        await self.cycle(5)
        assert int(self.dut.uio_oe.value) == 0

    async def frame(self, engine, transport, nibble):
        value = (nibble << 4) | (engine << 3) | (transport << 1)
        self.dut.ui_in.value = value | self.request
        await self.cycle()  # Bundled fields settle before the request toggle.
        self.request ^= 1
        self.dut.ui_in.value = value | self.request
        for _ in range(12):
            await self.cycle()
            if int(self.dut.uo_out.value) & 1 == self.request:
                return
        raise AssertionError("public loader ACK timeout")

    async def command(self, engine, operation, value):
        await self.frame(engine, 0, value & 15)
        await self.frame(engine, 1, value >> 4)
        await self.frame(engine, 2, operation)

    async def word(self, engine, value):
        await self.command(engine, 1, value & 255)
        await self.command(engine, 2, value >> 8)

    async def load(self, engine, words):
        await self.command(engine, 3, 0)  # STOP
        await self.command(engine, 3, 2)  # CLEAR
        await self.command(engine, 0, 0)
        for word in words:
            await self.word(engine, word)
        assert await self.status(engine) == 0

    async def status(self, engine):
        await self.frame(engine, 3, 1)
        return (int(self.dut.uo_out.value) >> 1) & 15

    def pins(self, engine):
        return ((int(self.dut.uio_out.value) >> (4 * engine)) & 15,
                (int(self.dut.uio_oe.value) >> (4 * engine)) & 15)


@cocotb.test()
async def both_engines_reach_upper_half_and_final_word(dut):
    """Exercise the selected capacity, the host PC command and overflow on both engines."""
    capacity = 512 if os.environ.get("HARDWARE_PROFILE") in ("flex-sram-512", "flex-quad-512", "flex-quad-wide-v1") else 128
    link = Link(dut)
    await link.reset()
    for engine in (0, 1):
        words = [0x2000] * capacity
        words[0:2] = [0xB001, 0x3046]  # OUT direction and JMP 70.
        words[70:72] = [0x1000 | (engine + 2), 0xD000]
        words[-1] = 0  # HALT is a written valid word, not unwritten memory.
        await link.load(engine, words)
        # The auto-increment cursor is now one past the final valid word.
        await link.word(engine, 1)
        assert await link.status(engine) == 8
        await link.command(engine, 3, 0)  # Clear loader error via STOP.
        await link.command(engine, 3, 1)
        await link.cycle(8)
        assert await link.status(engine) == 2  # Healthy PAUSE.
        assert link.pins(engine) == (engine + 2, 1)
        await link.command(engine, 1, (capacity - 1) & 255)
        await link.command(engine, 3, 0x28 if capacity == 512 else 7)  # Paused PC replacement.
        await link.command(engine, 3, 5)  # RESUME.
        await link.cycle(5)
        assert await link.status(engine) == 1
        assert link.pins(engine)[1] == 0


@cocotb.test()
async def stopped_clock_reset_invalidates_both_programs(dut):
    """Pulse reset with the clock held in either phase; mask and reload."""
    link = Link(dut)
    for stopped_phase in (0, 1):
        await link.reset()
        for engine in (0, 1):
            await link.load(engine, [0xB001, 0x1000, 0xD000, 0])
            await link.command(engine, 3, 1)
            await link.cycle(5)
            assert await link.status(engine) == 2
            assert link.pins(engine) == (0, 1)
        dut.clk.value = stopped_phase
        await Timer(25, unit="ns")
        dut.rst_n.value = 0
        await Timer(7, unit="ns")
        assert int(dut.uio_oe.value) == 0
        assert int(dut.uio_out.value) == 0
        assert int(dut.uo_out.value) == 0
        dut.ui_in.value = 0
        link.request = 0
        dut.rst_n.value = 1
        await Timer(20, unit="ns")
        assert int(dut.uio_oe.value) == 0  # No clock, no reset release.
        await link.cycle(5)
        for engine in (0, 1):
            await link.command(engine, 3, 1)
            await link.cycle(5)
            assert await link.status(engine) == 4  # Stale program is invalid.
            assert link.pins(engine)[1] == 0
            await link.load(engine, [0])
            await link.command(engine, 3, 1)
            await link.cycle(5)
            assert await link.status(engine) == 1


@cocotb.test()
async def peer_loading_pause_and_fault_do_not_change_running_trace(dut):
    """Compare exact public pin traces, in both directions, with peer stress."""
    link = Link(dut)
    for running_engine in (0, 1):
        peer = 1 - running_engine
        traces = []
        for stress_peer in (False, True):
            await link.reset()
            await link.load(running_engine,
                            [0xB001, 0x1000, 0x2002, 0x1001, 0x2002, 0x3001])
            await link.command(running_engine, 3, 1)
            trace = []
            link.observer = lambda: trace.append(link.pins(running_engine))
            if stress_peer:
                await link.load(peer, [0xB001, 0x1001, 0xD000, 0])
                await link.command(peer, 3, 1)
                await link.cycle(5)
                assert await link.status(peer) == 2
                await link.command(peer, 0, 0)  # Program writes while paused fail.
                assert await link.status(peer) == 10
                await link.command(peer, 3, 0)
                await link.load(peer, [1])  # Invalid opcode faults only this bank.
                await link.command(peer, 3, 1)
                await link.cycle(5)
                assert await link.status(peer) == 4
                await link.load(peer, [0x2000] * 20 + [0])
                await link.frame(peer, 1, 1)  # High nibble without low is invalid.
                assert await link.status(peer) == 8
                assert await link.status(running_engine) == 0
            assert len(trace) < 2048
            await link.cycle(2048 - len(trace))
            link.observer = None
            assert all(direction == 1 for _, direction in trace)
            assert sum(a != b for a, b in zip(trace, trace[1:])) > 100
            traces.append(trace)
        assert traces[0] == traces[1], "peer activity changed an independent engine"
