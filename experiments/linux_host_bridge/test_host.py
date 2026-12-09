# SPDX-License-Identifier: GPL-2.0-only
import copy
import ctypes
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiments.linux_host_bridge import host
from experiments.transaction_lifetime.program import firmware

IDENTITY = dict(program_sha256=host.PROGRAM_SHA256, program_word_count=64,
                sdk_revision=host.SDK_REVISION, board_identity='ETR revision 3.3 candidate',
                frequency_hz=20_000_000, hardware_profile="legacy-v1", engine=0)

class Clock:
    def __init__(self): self.value = 1_000_000_000
    def __call__(self): return self.value

class Board:
    def __init__(self, clock):
        self.clock = clock
        self.delay = 1_000_000
        self.calls = []
        self.arm = dict(IDENTITY, state='armed', active_limit_us=50000,
                        status=0x10, event_seen=False)
        self.final = dict(IDENTITY, state='complete', event_seen=True,
                          stimulus_valid=True, event_elapsed_us=2000,
                          event_status=0x10, p2_high_observed=True,
                          post_event_status=0x80)
    def call(self, op, **kwargs):
        self.calls.append(op)
        if op == 'describe': return dict(self.arm, state='loaded')
        if op == 'arm':
            self.clock.value += self.delay
            return self.arm.copy()
        if op == 'finish': return self.final.copy()
        if op == 'close': return {'state': 'closed'}
        raise AssertionError(op)

class Bridge:
    def __init__(self, clock):
        self.clock = clock
        self.calls = []
        self.pause_before_kernel = 0
        self.served = 1
    def prepare(self): return {'version': 1, 'prepared': 1, 'generation': 7}
    def trigger(self, generation, deadline):
        self.calls.append((generation, deadline))
        self.clock.value += self.pause_before_kernel
        # This is a host transcript for kernel refusal, not execution of C.
        if self.clock.value >= deadline: raise OSError('kernel ETIME')
        self.fired = self.clock.value
    def status(self):
        return {'version': 1, 'prepared': 1, 'generation': 7,
                'other_services': self.served, 'other_pending': 0,
                'triggered_ns': self.fired}

class Observer:
    def __init__(self, clock=None): self.clock = clock
    def observe(self, duration):
        timestamp = self.clock.value + 2_000_000 if self.clock is not None else 1_003_000_000
        if self.clock is not None:
            self.clock.value += duration * 1_000_000
        return [{'timestamp': timestamp, 'id': 1}]

class HostTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(); self.board = Board(self.clock)
        self.bridge = Bridge(self.clock); self.observer = Observer(self.clock)
    def run_case(self):
        return host.run(self.board, self.bridge, self.observer, self.clock)
    def test_valid_latched_stimulus_survives_later_watchdog(self):
        result = self.run_case()
        self.assertTrue(result['fixture_valid'])
        self.assertEqual(result['rising_notifications'], 1)
        self.assertEqual(result['board_final']['post_event_status'], 0x80)
    def test_slow_usb_never_triggers(self):
        self.board.delay = host.LEASE_NS
        result = self.run_case()
        self.assertFalse(result['fixture_valid']); self.assertEqual(self.bridge.calls, [])
    def test_process_paused_before_ioctl_kernel_rejection_is_invalid_fixture(self):
        self.bridge.pause_before_kernel = host.LEASE_NS
        result = self.run_case()
        self.assertFalse(result['fixture_valid']); self.assertIn('kernel ETIME', result['fixture_error'])
    def test_wrong_program_never_triggers(self):
        self.board.arm['program_sha256'] = '0' * 64
        self.assertFalse(self.run_case()['fixture_valid']); self.assertEqual(self.bridge.calls, [])
    def test_wrong_clock_never_triggers(self):
        self.board.arm['frequency_hz'] = 19_999_999
        self.assertFalse(self.run_case()['fixture_valid']); self.assertEqual(self.bridge.calls, [])
    def test_fault_before_trigger_refused(self):
        self.board.arm['status'] = 0x90
        self.assertFalse(self.run_case()['fixture_valid']); self.assertEqual(self.bridge.calls, [])
    def test_no_local_stimulus_invalid(self):
        self.board.final['event_seen'] = False
        self.assertFalse(self.run_case()['fixture_valid'])
    def test_stimulus_after_window_invalid(self):
        self.board.final['event_elapsed_us'] = 50000
        self.assertFalse(self.run_case()['fixture_valid'])
    def test_fault_at_stimulus_invalid(self):
        self.board.final['event_status'] = 0x90
        self.assertFalse(self.run_case()['fixture_valid'])
    def test_no_other_irq_service_invalid(self):
        self.bridge.served = 0
        self.assertFalse(self.run_case()['fixture_valid'])
    def test_final_identity_mismatch_invalid(self):
        self.board.final['sdk_revision'] = 'wrong'
        self.assertFalse(self.run_case()['fixture_valid'])
    def test_missing_gpio_event_preserved_as_outcome(self):
        self.observer.observe = lambda duration: []
        result = self.run_case()
        self.assertTrue(result['fixture_valid']); self.assertEqual(result['rising_notifications'], 0)
    def test_reference_program_matches_compiler(self):
        manifest = json.loads((Path(__file__).parent / 'program.json').read_text())
        words = firmware(manifest['recipe']).words
        self.assertEqual(len(words), 64)
        self.assertEqual(hashlib.sha256(b''.join(x.to_bytes(2, 'big') for x in words)).hexdigest(), host.PROGRAM_SHA256)
        self.assertEqual(manifest['program_sha256'], host.PROGRAM_SHA256)

    def test_flex_both_engines(self):
        for engine in (0, 1):
            self.board.arm.update(hardware_profile='flex-v2', engine=engine, status=0x21)
            self.board.final.update(hardware_profile='flex-v2', engine=engine, event_status=0x3f)
            result = host.run(self.board, self.bridge, self.observer, self.clock,
                              hardware_profile='flex-v2', engine=engine)
            self.assertTrue(result['fixture_valid'], result)

    def test_routing_declarations_and_receipts(self):
        for engine in (0,1):
            mapping=[engine*4+2,engine*4,5-engine*4,engine*4+3]
            self.board.arm.update(hardware_profile='flex-v3',engine=engine,status=0x20,pin_mapping=mapping,writable_mask=4)
            self.board.final.update(hardware_profile='flex-v3',engine=engine,event_status=0x20,pin_mapping=mapping,writable_mask=4)
            result=host.run(self.board,self.bridge,self.observer,self.clock,hardware_profile='flex-v3',engine=engine,pin_mapping=mapping,writable_mask=4)
            self.assertTrue(result['fixture_valid'],result)
            self.board.arm['pin_mapping']=list(reversed(mapping))
            result=host.run(self.board,self.bridge,self.observer,self.clock,hardware_profile='flex-v3',engine=engine,pin_mapping=mapping,writable_mask=4)
            self.assertFalse(result['fixture_valid'])

    def test_invalid_routing_refused_before_io(self):
        for mapping,mask in [(None,None),([0,1,2],4),([0,1,2,True],4),([0,0,2,3],7),([0,1,2,3],0),([0,1,2,3],True)]:
            with self.assertRaises(ValueError):
                host.run(self.board,self.bridge,self.observer,self.clock,hardware_profile='flex-v3',pin_mapping=mapping,writable_mask=mask)
        self.assertEqual(self.board.calls,[])
        self.assertEqual(self.bridge.calls,[])

    def test_wrong_profile_rejected_before_arm(self):
        self.board.arm['hardware_profile'] = 'flex-v2'
        self.assertFalse(self.run_case()['fixture_valid'])
        self.assertEqual(self.board.calls, ['describe'])
        self.assertEqual(self.bridge.calls, [])

    def test_wrong_engine_rejected_before_arm(self):
        self.board.arm.update(hardware_profile='flex-v2', engine=1)
        result = host.run(self.board, self.bridge, self.observer, self.clock,
                          hardware_profile='flex-v2', engine=0)
        self.assertFalse(result['fixture_valid'])
        self.assertEqual(self.board.calls, ['describe'])
        self.assertEqual(self.bridge.calls, [])

    def test_invalid_profile_no_io(self):
        with self.assertRaises(ValueError):
            host.run(self.board, self.bridge, self.observer, self.clock, hardware_profile='unknown')
        self.assertEqual(self.board.calls, [])

    def test_generation_change_invalid(self):
        original = self.bridge.status
        self.bridge.status = lambda: dict(original(), generation=8)
        self.assertFalse(self.run_case()['fixture_valid'])
    def test_wrong_event_kind_invalid(self):
        self.observer.observe = lambda duration: [{'id': 2, 'timestamp': 1}]
        self.assertFalse(self.run_case()['fixture_valid'])

    def test_events_before_trigger_are_not_counted_as_trial_success(self):
        events = [{'id': 1, 'timestamp': self.clock.value - 1}]
        self.observer.observe = lambda duration: events
        result = self.run_case()
        self.assertFalse(result['fixture_valid'])
        self.assertEqual(result['events'], events)
        self.assertNotIn('rising_notifications', result)
        self.assertIn('outside this trial', result['fixture_error'])

    def test_missing_boolean_or_future_timestamp_is_invalid(self):
        for timestamp in (None, True, 9_000_000_000):
            with self.subTest(timestamp=timestamp):
                self.setUp()
                self.observer.observe = lambda duration: [{'id': 1, 'timestamp': timestamp}]
                result = self.run_case()
                self.assertFalse(result['fixture_valid'])
                self.assertEqual(result['events'][0]['timestamp'], timestamp)

    def test_event_queued_after_trigger_before_observation_is_valid(self):
        self.observer.observe = lambda duration: [{'id': 1, 'timestamp': self.clock.value}]
        result = self.run_case()
        self.assertTrue(result['fixture_valid'], result)
        self.assertEqual(result['rising_notifications'], 1)


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sys = self.root / 'gpio'; self.sys.mkdir()
        self.dt = self.root / 'dt'; self.dt.mkdir()
        self.controller = self.dt / 'i2c'; self.controller.mkdir()
        self.node = self.controller / 'gpio@20'; self.node.mkdir()
        self.device = self.root / '1-0020'; self.device.mkdir()
        (self.device / 'of_node').symlink_to(self.node)
        (self.sys / 'gpiochip9').mkdir()
        (self.sys / 'gpiochip9' / 'device').symlink_to(self.device)
        self.bridge = self.dt / 'tt_linux_bridge'; self.bridge.mkdir()
        (self.node / 'compatible').write_bytes(b'microchip,mcp23017\0')
        (self.controller / 'compatible').write_bytes(b'brcm,bcm2711-i2c\0brcm,bcm2835-i2c\0')
        self.cells(self.controller, 'clock-frequency', [83333])
        self.cells(self.node, 'reg', [32])
        for node in (self.node, self.bridge):
            self.cells(node, 'interrupt-parent', [40])
            self.cells(node, 'interrupts', [17, 8])
        self.cells(self.bridge, 'parent-gpios', [40, 17, 1])
        self.cells(self.bridge, 'other-gpios', [40, 27, 1])
    def cells(self, directory, name, values):
        (directory / name).write_bytes(b''.join(x.to_bytes(4, 'big') for x in values))
    def run_case(self): return host.preflight('/dev/gpiochip9', self.sys, self.dt)
    def test_matching_profile(self):
        self.assertEqual(self.run_case()['effective_dt_i2c_hz'], 83333)
    def test_wrong_frequency(self):
        self.cells(self.controller, 'clock-frequency', [100000])
        with self.assertRaisesRegex(RuntimeError, 'frequency'): self.run_case()
    def test_wrong_other_gpio(self):
        self.cells(self.bridge, 'other-gpios', [40, 22, 1])
        with self.assertRaisesRegex(RuntimeError, 'routing'): self.run_case()
    def test_wrong_parent_irq(self):
        self.cells(self.node, 'interrupts', [17, 2])
        with self.assertRaisesRegex(RuntimeError, 'routing'): self.run_case()
    def test_different_gpiochip_parent(self):
        wrong = self.root / '1-0021'; wrong.mkdir()
        (self.sys / 'gpiochip9' / 'device').unlink()
        (self.sys / 'gpiochip9' / 'device').symlink_to(wrong)
        with self.assertRaisesRegex(RuntimeError, 'address0x20'): self.run_case()

if __name__ == '__main__': unittest.main()
