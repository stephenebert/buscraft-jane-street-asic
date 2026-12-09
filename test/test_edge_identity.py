# SPDX-License-Identifier: Apache-2.0
"""Exercise firmware capability negotiation before STOP, CLEAR or writes."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'demo/asic-bringup'), str(ROOT/'demo/asic-startup'), str(ROOT/'test')]
from diagnostic_host import Engine, Link
from flex_host import Engine as AckEngine, CommandRejected, HostError
from hardware_identity import EDGE_IDENTITY, IDENTITY
from loader import LoaderError
from service import image_digest
from experiments.identity_host.test_host import Device
import test_continuous_service
import test_linux_host_diagnostic
from tools.diagnostic_upload import upload_verified_program
from tools.program_upload import upload_program
from tools.protocol_program import Assembler, EDGE_INSTRUCTION_SET, edge_shift, halt
from tools.reply_sequence import image


class EdgeIdentityTests(unittest.TestCase):
    def setUp(self):
        self.dev = Device()
        self.dev.memory[0] = 0x3000
        self.dev.running = True
        self.engine = Engine(self.dev, 0)
        code = Assembler("flex-v3", instruction_set=EDGE_INSTRUCTION_SET)
        code.emit(edge_shift(0, 1, 1), halt())
        self.program = code.finish()

    def assert_only_identity_read(self):
        self.assertEqual(self.dev.memory, {0: 0x3000})
        self.assertTrue(self.dev.running)
        cmds = [item for item in self.dev.calls if item[0] == 'command']
        self.assertTrue(cmds)
        self.assertTrue(all(c[2] == 3 and 0x20 <= c[3] <= 0x25 for c in cmds))

    def test_old_and_mixed_identities_preserve_running_image(self):
        old, new = dict(IDENTITY), dict(EDGE_IDENTITY)
        for reported in (old, dict(old, features=new['features']), dict(new, features=old['features']),
                         dict(new, build_profile=old['build_profile']), dict(new, isa=old['isa'])):
            for entry in (upload_program, upload_verified_program):
                with self.subTest(identity=reported, entry=entry.__name__):
                    self.dev.identity = reported
                    self.dev.calls.clear()
                    with self.assertRaises((ValueError, HostError)):
                        entry(self.engine, self.program, hardware_instruction_set=EDGE_INSTRUCTION_SET)
                    self.assert_only_identity_read()

    def test_verified_upload_identifies_reads_every_slot_and_leaves_stopped(self):
        self.dev.identity = dict(EDGE_IDENTITY)
        result = upload_verified_program(self.engine, self.program,
                                         hardware_instruction_set=EDGE_INSTRUCTION_SET)
        self.assertEqual(result['hardware_identity'], dict(EDGE_IDENTITY))
        self.assertEqual(result['transport_receipt']['slots_verified'], 128)
        self.assertEqual(self.dev.memory, dict(enumerate(self.program.words)))
        self.assertFalse(self.dev.running)
        self.assertNotIn(('command', 0, 3, 1), self.dev.calls)

    def test_edge_declaration_on_halt_only_still_probes(self):
        self.program.words = [0]
        with self.assertRaisesRegex(ValueError, 'unsupported'):
            upload_program(self.engine, self.program, hardware_instruction_set=EDGE_INSTRUCTION_SET)
        self.assert_only_identity_read()

    def test_ack_only_transport_cannot_load_raw_or_assembled_edge_words(self):
        ack = AckEngine(self.dev, 0)
        with self.assertRaisesRegex(CommandRejected, 'identification'):
            ack.replace(self.program.words)
        with self.assertRaisesRegex(ValueError, 'identification'):
            upload_program(ack, self.program, hardware_instruction_set=EDGE_INSTRUCTION_SET)
        self.assertEqual(self.dev.calls, [])
        self.assertTrue(self.dev.running)

    def test_unspecified_edge_opcode_is_checked_on_diagnostic_raw_upload(self):
        for upload in (self.engine.replace_verified, self.engine.replace):
            with self.assertRaisesRegex(CommandRejected, 'feature bit'):
                upload(self.program.words)
            self.assert_only_identity_read()

    def test_continuous_service_rejects_mislabeled_and_unsupported_images_before_stop(self):
        service, dev = test_continuous_service.ContinuousServiceTests().fixture()
        dev.running[0] = True
        before = service.image
        verification = service._verification
        src = image(clock_mhz=20)
        src.update(words=self.program.words, word_count=len(self.program.words),
                   image_sha256=image_digest(self.program.words))
        service.stop = Mock(side_effect=AssertionError('unexpected STOP'))
        service.identify = Mock(return_value=dict(IDENTITY))
        with self.assertRaisesRegex(LoaderError, 'declared image ISA'):
            service.load_image(src)
        service.identify.assert_not_called()
        self.assertEqual(dev.calls, [])
        src['instruction_set'] = EDGE_INSTRUCTION_SET
        with self.assertRaisesRegex(LoaderError, 'unsupported'):
            service.load_image(src)
        service.identify.assert_called_once()
        service.stop.assert_not_called()
        self.assertIs(before, service.image)
        self.assertIs(verification, service._verification)
        self.assertEqual(dev.running, [True, True])
        self.assertEqual(dev.global_actions, [])

    def test_stopped_fault_still_requires_compatible_identity_before_writes(self):
        service, dev = test_continuous_service.ContinuousServiceTests().fixture()
        candidate = dict(image(clock_mhz=20), instruction_set=EDGE_INSTRUCTION_SET)
        stopped_fault = dict(running=False, paused=False, fault=True, loader_error=False)
        service.identify = Mock(return_value=dict(IDENTITY))
        with patch.object(service._link, 'engine', return_value=Mock(status=lambda: stopped_fault)):
            with self.assertRaisesRegex(LoaderError, 'unsupported'):
                service.load_image(candidate)
        service.identify.assert_called_once()
        self.assertEqual(dev.commit_count, 1)  # Only the recovery STOP.
        self.assertEqual(dev.mem, [[0x1111], [0x2222]])
        self.assertEqual(dev.running, [False, True])
        self.assertEqual(dev.global_actions, [])

    def test_uncertain_edge_status_invalidates_without_attempting_stop(self):
        for failure in (OSError, ValueError, KeyboardInterrupt):
            with self.subTest(failure=failure):
                service, dev = test_continuous_service.ContinuousServiceTests().fixture()
                dev.running[0] = True
                dev.fail_at, dev.failure = 1, failure
                candidate = dict(image(clock_mhz=20), instruction_set=EDGE_INSTRUCTION_SET)
                with self.assertRaises(KeyboardInterrupt if failure is KeyboardInterrupt else LoaderError):
                    service.load_image(candidate)
                self.assertEqual(dev.calls, [('read', None)])
                self.assertFalse(service.prepared or service._link.valid)
                self.assertIsNone(service.image)
                self.assertIsNone(service._verification)
                self.assertEqual(dev.running, [True, True])
                self.assertEqual(dev.global_actions, [])

    def test_failed_stop_confirmation_invalidates_without_retry(self):
        service, dev = test_continuous_service.ContinuousServiceTests().fixture()
        class UnreadableStatus:
            @property
            def value(self):
                raise OSError('status read failed')
            @value.setter
            def value(self, _):
                pass
        dev.tt.uo_out = UnreadableStatus()
        candidate = dict(image(clock_mhz=20), instruction_set=EDGE_INSTRUCTION_SET)
        service.identify = Mock(return_value=dict(EDGE_IDENTITY))
        with self.assertRaisesRegex(LoaderError, 'status read failed'):
            service.load_image(candidate)
        self.assertFalse(service.prepared or service._link.valid)
        self.assertIsNone(service.image)
        self.assertIsNone(service._verification)
        self.assertEqual(dev.commit_count, 1)
        self.assertEqual(dev.running, [False, True])
        self.assertEqual(dev.global_actions, [])

    def test_broken_identity_frame_is_not_treated_as_a_validation_error(self):
        service, dev = test_continuous_service.ContinuousServiceTests().fixture()
        dev.running[0] = True
        def read():
            if service._link.frames == 1:  # Status completed, identity cannot begin.
                raise ValueError('invalid board sample')
            return dev.read()
        service._link = Link(dev.write, read, dev.advance)
        candidate = dict(image(clock_mhz=20), instruction_set=EDGE_INSTRUCTION_SET)
        with self.assertRaisesRegex(LoaderError, 'invalid board sample.*link invalid'):
            service.load_image(candidate)
        self.assertFalse(service.prepared or service._link.valid)
        self.assertIsNone(service.image)
        self.assertIsNone(service._verification)
        self.assertEqual(dev.commit_count, 0)
        self.assertEqual(dev.running, [True, True])
        self.assertEqual(dev.global_actions, [])

    def test_linux_rejects_identity_change_between_description_and_arm(self):
        fixture = test_linux_host_diagnostic.DiagnosticHostTests()
        fixture.setUp()
        original = fixture.board.call
        def switch(op, **kwargs):
            got = original(op, **kwargs)
            if op == 'arm':
                got['hardware_identity'] = dict(EDGE_IDENTITY)
            return got
        fixture.board.call = switch
        self.assertFalse(fixture.run_case()['fixture_valid'])
        self.assertEqual(fixture.bridge.calls, [])
        self.assertEqual(fixture.board.calls, ['describe','arm','close'])


if __name__ == '__main__':
    unittest.main()
