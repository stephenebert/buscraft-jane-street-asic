# SPDX-License-Identifier: Apache-2.0
"""Actual board adapters over an SDK-shaped public-pin RPC facade.

The facade does not emulate SDK internals, RP2040 execution or wall-clock PWM.
The parent process obtains every ASIC response from the selected RTL simulation.
"""
if not __debug__:
    raise SystemExit("identity adapter validation requires assertions; do not use Python -O/-OO")

import gc
import json
import sys
sys.path[:0] = ['demo/asic-bringup', 'demo/asic-startup']
from loader import Loader, LoaderError, SDK_REVISION
from continuous import ContinuousLoader
from diagnostic_host import IDENTITY
from clock_profiles import DEFAULT, EXPERIMENTAL, identity as clock_identity


def rpc(op, value=0):
    print(json.dumps({'op': op, 'value': value}))
    sys.stdout.flush()
    response = json.loads(sys.stdin.readline())
    if 'error' in response: raise RuntimeError(response['error'])
    return response['value']


class Box:
    def __init__(self, **values):
        for name, value in values.items(): setattr(self, name, value)


class Port:
    def __init__(self, board, name): self.board, self.name, self.stored = board, name, 0
    @property
    def value(self):
        if self.name == 'uo_out': return rpc(2)[0]
        if self.name == 'uio_out': return rpc(2)[1]
        return self.stored
    @value.setter
    def value(self, value):
        self.stored = value
        if self.name == 'ui_in': rpc(0, value)


class Pin:
    def __init__(self, board, index, uio=False):
        self.board, self.index, self.mode, self.pull = board, index, 0, 0
        self.uio = uio
    def __call__(self):
        if self.uio:
            # This bridge holds the external UIO inputs low when the ASIC releases them.
            _, output, enable = rpc(2)
            return (output & enable) >> self.index & 1
        return self.board.ui_in.value >> self.index & 1


class Pins:
    IN, OUT = 0, 1
    def __init__(self, board):
        self.board = board
        for i in range(8):
            setattr(self, 'ui_in%d' % i, Pin(board, i))
            setattr(self, 'uio%d' % i, Pin(board, i, uio=True))
    def project_clk_driven_by_RP2(self, value): self.board.clock_owned = value


class Shuttle:
    def __init__(self, board): self.board, self.enabled = board, None
    def enable(self, design):
        assert design is self.board.design
        self.enabled = design
        self.board.uio_oe_pico.value = 0
        rpc(7, 1)
        return True


class Board:
    mode = 1
    def __init__(self):
        self.design = object(); self.pins = Pins(self); self.shuttle = Shuttle(self)
        self.manual_project_clock = Box(monitoring=True)
        self.apply_configs = True; self.is_auto_clocking = False; self.clock_owned = False
        self.clock_level = self.reset_level = self.time_us = 0
        self.auto_clocking_freq = 0
        for name in ('ui_in', 'uio_in', 'uio_out', 'uo_out', 'uio_oe_pico'):
            setattr(self, name, Port(self, name))
    def reset_project(self, asserted):
        self.reset_level = int(not asserted); rpc(5, self.reset_level)
    def rst_n(self): return self.reset_level
    def clock_project_stop(self): self.is_auto_clocking = False
    def clock_project_PWM(self, frequency, **kwargs):
        assert self.reset_level == 0
        self.is_auto_clocking = True; self.auto_clocking_freq = frequency
    def clk(self, value=None):
        assert not self.is_auto_clocking, 'manual clock used during PWM'
        if value is not None:
            assert self.clock_owned
            self.clock_level = value; rpc(6, value)
        return self.clock_level
    def sleep_ms(self, delay): self.time_us += delay * 1000
    def sleep_us(self, delay):
        self.time_us += delay
        if self.is_auto_clocking: rpc(1, delay * (self.auto_clocking_freq // 1000000))
    def ticks_us(self): return self.time_us
    def ticks_diff(self, a, b): return a - b


def make(continuous=False, mode='identity-readback-v1', engine=0, clock_profile=DEFAULT):
    board = Board()
    args = dict(board_identity='SIMULATED SDK-shaped RTL facade', sdk_revision=SDK_REVISION,
                exclusive_controls=True, compatible_board=True, hardware_profile='flex-v3',
                design_profile='flex-v3', engine=engine, pin_mapping=tuple(engine*4+i for i in range(4)),
                writable_mask=15, program_verification=mode)
    if continuous:
        c = ContinuousLoader(board, board.design, board.sleep_ms, board.sleep_us,
                             board.ticks_us, board.ticks_diff, clock_profile=clock_profile, **args)
    else: c = Loader(board, board.design, board.sleep_ms, **args)
    return c, board


def reject(action, text):
    try: action()
    except LoaderError as error:
        assert text in str(error), str(error)
    else: raise AssertionError('accepted: ' + text)


def run(old=False):
    cases = []
    c, b = make()
    reject(c.start, 'readback')
    if old:
        before = rpc('stats')
        reject(lambda: c.replace([0]), 'rejected')
        after = rpc('stats')
        assert after['writes'] == before['writes'] and after['starts'] == before['starts']
        reject(c.start, 'readback'); c.close()
        c, b = make(mode='ack-only')
        r = c.replace([0xB004, 0x1004, 0x3002]); assert r['program_verification'] == 'ack-only'
        c.start(); c.step(8); assert rpc(2)[2] == 4
        c.close(); assert rpc(2)[2] == 0
        return ['old_hardware_refused_before_writes', 'explicit_legacy_upload_starts']
    assert c.identify() == dict(IDENTITY)
    assert c.read_instruction(127) == {'word': 0, 'valid': False}
    for selected, words in ((0, [0xB004, 0x1004, 0x3002]), (1, [0x3000] + [0] * 127)):
        c.select_engine(selected, pin_mapping=tuple(selected*4+i for i in range(4)), writable_mask=15)
        reject(c.start, 'readback')
        receipt = c.replace_verified(words)
        assert receipt['hardware_identity'] == dict(IDENTITY)
        assert receipt['slots_verified'] == 128 and receipt['invalid_tail_verified'] == 128-len(words)
        assert not c._link.engine(selected).status()['running']
        assert c.read_instruction(len(words)-1) == {'word': words[-1], 'valid': True}
        c.start(); c.step(8)
        reject(lambda: c.read_instruction(0), 'already-stopped')
        c.stop()
        cases.append('manual_verified_engine%d_%d_words' % (selected, len(words)))
    c.select_engine(0, pin_mapping=(0, 1, 2, 3), writable_mask=15)
    c.replace([0xD000, 0]); c.start(); c.step(8)
    reject(lambda: c.read_instruction(0), 'already-stopped'); c.stop()
    cases.append('paused_readback_refused')
    c.replace([0x3000]); c._command(3, 2)
    reject(c.start, 'readback'); assert c.read_instruction(0) == {'word': 0, 'valid': False}
    cases.append('clear_invalidates_start_authorization')
    c.select_engine(1, pin_mapping=(4, 5, 6, 7), writable_mask=15)
    c.replace([0xB001, 0x1001, 0x3002]); c.start(); c.step(8)
    c.select_engine(0, pin_mapping=(0, 1, 2, 3), writable_mask=15)
    rpc('corrupt', 1)
    before = rpc('stats')
    reject(lambda: c.replace([0x3000]), 'readback differs')
    assert rpc('stats')['starts'] == before['starts']
    assert not c.prepared and not c._link.valid and b.rst_n() == 1
    assert b.uio_oe_pico.value == 0 and rpc(2)[2] == 16
    reject(c.start, 'readback')
    c.close(); assert b.rst_n() == 0 and rpc(2)[2] == 0
    cases.append('corrupt_upload_refused_peer_preserved_then_explicit_close')
    c, b = make(); c.replace([0x3000]); b.uio_oe_pico.value = 1
    before = rpc('stats')
    reject(c.start, 'Pico drive mask')
    assert rpc('stats')['starts'] == before['starts'] and b.uio_oe_pico.value == 0
    assert b.rst_n() == 1
    c.close(); cases.append('ownership_loss_releases_without_global_reset')
    c, b = make(continuous=True)
    assert b.is_auto_clocking and b.auto_clocking_freq == 20000000
    receipt = c.replace([0xB004, 0x1000, 0x2FFF, 0x1004, 0x3004])
    assert receipt['clock'] == 'continuous_pwm' and receipt['slots_verified'] == 128
    description = c.describe(); assert description['hardware_identity'] == dict(IDENTITY)
    armed = c.arm(); assert armed['words_verified'] == 5 and armed['state'] == 'armed'
    b.sleep_us(250)
    assert c.poll()['event_seen']
    final = c.finish(); assert final['slots_verified'] == 128 and final['state'] == 'complete'
    assert b.rst_n() == 0 and not b.is_auto_clocking and rpc(2)[2] == 0
    cases.append('continuous_reset_handover_verified_arm_event_finish')
    c, b = make(continuous=True)
    before = rpc('stats')
    rpc('corrupt', 1)
    reject(lambda: c.start_peer(1, [0x3000], pin_mapping=(4, 5, 6, 7), writable_mask=15), 'readback differs')
    assert rpc('stats')['starts'] == before['starts'] and b.is_auto_clocking and b.rst_n() == 1
    c.close(); cases.append('continuous_peer_corruption_never_starts')
    c, b = make(continuous=True, clock_profile=EXPERIMENTAL)
    c.replace([0xB004, 0x1000, 0x2FFF, 0x1004, 0x3004])
    before = rpc('stats')
    reject(c.arm, 'clock profile identity mismatch')
    assert rpc('stats')['starts'] == before['starts']
    armed = c.arm(**clock_identity(EXPERIMENTAL))
    assert armed['frequency_hz'] == 40000000 and armed['active_limit_us'] == 24000
    b.sleep_us(150); assert c.poll()['event_seen']
    final = c.finish(); assert final['hardware_identity'] == dict(IDENTITY)
    assert b.rst_n() == 0 and not b.is_auto_clocking and rpc(2)[2] == 0
    cases.append('explicit_40mhz_contract_verified_arm_event_finish')
    return cases


if __name__ == '__main__':
    gc.collect()
    initial_free = gc.mem_free() if hasattr(gc, 'mem_free') else None
    cases = run(len(sys.argv) > 1 and sys.argv[1] == 'old')
    gc.collect()
    print(json.dumps({'result': {'status': 'passed', 'cases': cases, 'initial_free': initial_free,
                                'final_free': gc.mem_free() if hasattr(gc, 'mem_free') else None}}))
    sys.stdout.flush()
