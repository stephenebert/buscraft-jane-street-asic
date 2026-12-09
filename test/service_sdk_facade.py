# SPDX-License-Identifier: Apache-2.0
"""SDK-shaped facade over public-pin RPC. No SDK/board timing is emulated."""
from types import SimpleNamespace


class Port:
    def __init__(self, board, name):
        self.board, self.name, self.stored = board, name, 0
    @property
    def value(self):
        if self.name in ('uo_out', 'uio_out'):
            return self.board.call(2)[0 if self.name == 'uo_out' else 1]
        return self.stored
    @value.setter
    def value(self, value):
        self.stored = value
        if self.name == 'ui_in':
            self.board.record_ui(value)
            self.board.call(0, value)


class Pin:
    def __init__(self, board, index, uio=False):
        self.board, self.index, self.mode, self.pull = board, index, 0, 0
        self.uio = uio
    def __call__(self):
        return (self.board.call(9)[1] if self.uio else self.board.ui_in.value) >> self.index & 1


class Pins:
    IN, OUT = 0, 1
    def __init__(self, board):
        self.board = board
        for i in range(8):
            setattr(self, 'ui_in%d'%i, Pin(board,i))
            setattr(self, 'uio%d'%i, Pin(board,i,uio=True))
    def project_clk_driven_by_RP2(self, value):
        self.board.clock_owned = value


class Board:
    mode = 1
    def __init__(self, rpc, io_clocks=1):
        self.rpc, self.io_clocks = rpc, io_clocks
        self.design = object(); self.pins = Pins(self)
        self.shuttle = SimpleNamespace(enabled=None, enable=self.enable)
        self.manual_project_clock = SimpleNamespace(monitoring=True)
        self.apply_configs = True; self.is_auto_clocking = False; self.clock_owned = False
        self.clock_level = self.reset_level = self.time_us = 0
        self.auto_clocking_freq = 0
        self.global_actions = []; self.commands = []; self.frames = []
        self.request = self.low = self.high = 0
        for name in ('ui_in', 'uio_in', 'uio_out', 'uo_out', 'uio_oe_pico'):
            setattr(self, name, Port(self, name))
    def call(self, op, value=0):
        # Explicit synthetic callback latency allows the RTL peer to advance
        # during UI writes/UO reads. It is not a MicroPython speed estimate.
        if self.is_auto_clocking and self.io_clocks:
            self.rpc(1, self.io_clocks)
        return self.rpc(op, value)
    def enable(self, design):
        if design is not self.design:
            raise ValueError('unknown design')
        self.shuttle.enabled = design; self.uio_oe_pico.value = 0
        self.rpc(7,1)
        return True
    def record_ui(self, value):
        if value & 1 == self.request:
            return
        self.request = value & 1
        engine, transport, nibble = value >> 3 & 1, value >> 1 & 3, value >> 4
        self.frames.append((engine,transport,nibble))
        if transport == 0: self.low = nibble
        elif transport == 1: self.high = nibble
        elif transport == 2: self.commands.append((engine,nibble,self.low | self.high << 4))
    def reset_project(self, asserted):
        self.global_actions.append(('reset', asserted))
        self.reset_level = int(not asserted)
        if asserted: self.request = self.low = self.high = 0
        self.rpc(5, self.reset_level)
    def rst_n(self): return self.reset_level
    def clock_project_stop(self):
        self.global_actions.append(('clock-stop',))
        self.is_auto_clocking = False
    def clock_project_PWM(self, frequency, **kwargs):
        if self.reset_level != 0:
            raise RuntimeError('clock handover must occur in reset')
        self.global_actions.append(('pwm',frequency))
        self.is_auto_clocking = True; self.auto_clocking_freq = frequency
    def clk(self, value=None):
        if self.is_auto_clocking:
            raise RuntimeError('manual clock used during PWM')
        if value is not None:
            if not self.clock_owned: raise RuntimeError('manual clock not owned')
            self.clock_level = value; self.rpc(6,value)
        return self.clock_level
    def sleep_ms(self, delay): self.time_us += delay * 1000
    def sleep_us(self, delay):
        self.time_us += delay
        if self.is_auto_clocking: self.rpc(1,delay * (self.auto_clocking_freq // 1000000))
    def ticks_us(self): return self.time_us
    def ticks_diff(self, a,b): return a-b
