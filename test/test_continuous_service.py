# SPDX-License-Identifier: Apache-2.0
"""Service readiness, image binding and failure policy, independent of Icarus."""
import io
import json
from pathlib import Path
import sys
import unittest
from types import ModuleType
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'demo/asic-bringup'),str(ROOT/'demo/asic-startup')]
from service import ContinuousService, run_service
from loader import Loader, LoaderError
from diagnostic_host import IDENTITY
from experiments.controller_lifecycle.probe import Transport, controller
from tools.reply_sequence import image


class ContinuousServiceTests(unittest.TestCase):
    def fixture(self):
        dev=Transport(); c=controller(dev)
        c.__class__=ContinuousService
        c.acquisition_id=-1; c.service_state='loaded'
        dev.cs_high=True
        c.tt.pins.uio2=lambda: int(dev.cs_high)
        c.program_verification='identity-readback-v1'
        c.writable_mask=1
        c._verified_words=c._service_words=(0x3000,)
        c._service_engine=0
        c._verification=dict(words_verified=1,slots_verified=128,invalid_tail_verified=127,identity=dict(IDENTITY))
        c.image=dict(program_word_count=1,image_encoding='uint16-little-endian',image_sha256='bound',
                     instruction_set='byte-ops-v1',pin_mapping=[0,1,2,3],writable_mask=1,
                     clock_profile='supported-20mhz-v1',frequency_hz=20_000_000)
        return c,dev

    def test_service_refuses_ack_only_and_requires_explicit_clock(self):
        with self.assertRaisesRegex(LoaderError,'identity-readback'):
            ContinuousService(None,None,None,None,None,None,clock_profile='supported-20mhz-v1',
                              hardware_profile='flex-v3',program_verification='ack-only')
        with self.assertRaises(TypeError):
            ContinuousService(None,None,None,None,None,None,hardware_profile='flex-v3')

    def test_invalid_images_refused_before_transport(self):
        mutations=[lambda i:i['clock'].update(frequency_hz=40000000),
                   lambda i:i.update(image_encoding='big-endian'),lambda i:i.update(image_sha256='bad'),
                   lambda i:i.update(word_count=True),lambda i:i.update(writable_mask=4),
                   lambda i:i.update(instruction_set='unknown'),lambda i:i.update(words=[True])]
        for mutate in mutations:
            c,dev=self.fixture(); candidate=image(clock_mhz=20); mutate(candidate)
            with self.assertRaises(LoaderError): c.load_image(candidate)
            self.assertEqual(dev.calls,[])
            self.assertTrue(c.prepared and c._link.valid)

    def test_raw_upload_and_changed_wiring_refused_without_io(self):
        c,dev=self.fixture()
        with self.assertRaisesRegex(LoaderError,'load_image'): c.replace([0x3000])
        c.pin_mapping=(1,0,2,3)
        with self.assertRaisesRegex(LoaderError,'wiring changed'):
            c.restart_acquisition(acquisition_ready=True,acquisition_id=0)
        self.assertEqual(dev.calls,[])

    def test_coherent_clock_reconfiguration_cannot_reuse_old_image(self):
        c,dev=self.fixture()
        c.clock_profile='experimental-40mhz-v1';c.frequency_hz=40_000_000
        c.clocks_per_us=40;c.active_limit_us=24_000
        c.tt.is_auto_clocking=True;c.tt.auto_clocking_freq=40_000_000
        with self.assertRaisesRegex(LoaderError,'clock differs from the loaded image'):
            c.restart_acquisition(acquisition_ready=True,acquisition_id=0)
        self.assertEqual(dev.calls,[])

    def test_engine_selection_cannot_redirect_detach_to_peer(self):
        c,dev=self.fixture()
        with self.assertRaisesRegex(LoaderError,'service engine is fixed'):
            c.select_engine(1,pin_mapping=(4,5,6,7),writable_mask=1)
        self.assertEqual(dev.calls,[])
        c.close()
        self.assertTrue(dev.running[1]);self.assertEqual(dev.global_actions,[])

    def test_different_verified_image_cannot_reuse_loaded_metadata(self):
        c,dev=self.fixture();c._verified_words=(0x3001,)
        with self.assertRaisesRegex(LoaderError,'verified words differ'):
            c.restart_acquisition(acquisition_ready=True,acquisition_id=0)
        self.assertEqual(dev.calls,[])

    def test_false_ready_and_replayed_ids_do_not_emit_frames(self):
        c,dev=self.fixture()
        for ready in (False,None,1,'yes'):
            with self.assertRaises(LoaderError):c.restart_acquisition(acquisition_ready=ready,acquisition_id=0)
        self.assertEqual(dev.calls,[])
        c.restart_acquisition(acquisition_ready=True,acquisition_id=0)
        before=len(dev.calls)
        for request_id in (0,-1,True):
            with self.assertRaises(LoaderError):c.restart_acquisition(acquisition_ready=True,acquisition_id=request_id)
        self.assertEqual(len(dev.calls),before)
        self.assertTrue(dev.running[1]);self.assertEqual(dev.global_actions,[])

    def test_rejected_start_keeps_id_retryable_and_peer_live(self):
        c,dev=self.fixture();dev.reject_at=2 # STOP succeeds, START rejected
        with self.assertRaisesRegex(LoaderError,'rejected'):
            c.restart_acquisition(acquisition_ready=True,acquisition_id=0)
        self.assertEqual(c.acquisition_id,-1)
        self.assertTrue(c.prepared and c._link.valid)
        self.assertFalse(dev.running[0]);self.assertTrue(dev.running[1])
        c.restart_acquisition(acquisition_ready=True,acquisition_id=0)
        self.assertEqual(c.acquisition_id,0)
        self.assertEqual(dev.global_actions,[])

    def test_transport_failure_invalidates_but_does_not_reset_peer(self):
        c,dev=self.fixture();dev.fail_at=1
        with self.assertRaisesRegex(LoaderError,'link invalid'):
            c.restart_acquisition(acquisition_ready=True,acquisition_id=0)
        self.assertFalse(c.prepared or c._link.valid)
        self.assertIsNone(c.image);self.assertIsNone(c._verification)
        before=len(dev.calls);c.close()
        self.assertEqual(len(dev.calls),before)
        self.assertTrue(dev.running[1]);self.assertEqual(dev.global_actions,[])

    def test_serial_disconnect_stops_sensor_and_preserves_peer(self):
        c,dev=self.fixture();output=io.StringIO()
        run_service(c,io.StringIO('{"id":1,"op":"acquisition_ready","ready":true}\n'),output)
        self.assertTrue(json.loads(output.getvalue())['ok'])
        self.assertEqual(dev.running,[False,True]);self.assertEqual(dev.global_actions,[])
        self.assertFalse(c.prepared or c._link.valid)

    def test_serial_retry_after_rejected_start_needs_a_new_id(self):
        control, device = self.fixture()
        device.reject_at = 2
        requests = [dict(id=i, op='acquisition_ready', ready=True) for i in (10, 10, 11)]
        requests.append(dict(id=12, op='acquisition_complete', acquisition_id=11))
        incoming = io.StringIO(''.join(json.dumps(request) + '\n' for request in requests))
        outgoing = io.StringIO()
        run_service(control, incoming, outgoing)
        replies = [json.loads(line) for line in outgoing.getvalue().splitlines()]
        self.assertEqual([reply['ok'] for reply in replies], [False, False, True, True])
        self.assertIn('rejected', replies[0]['error'])
        self.assertIn('strictly increasing', replies[1]['error'])
        self.assertEqual(replies[3]['result']['acquisition_id'], 11)
        self.assertEqual(device.running, [False, True])
        self.assertEqual(device.global_actions, [])

    def test_serial_write_failure_detaches_sensor_and_preserves_peer(self):
        c,dev=self.fixture()
        class FailedOutput:
            def write(self,text): raise OSError('serial disconnected')
        with self.assertRaisesRegex(OSError,'serial disconnected'):
            run_service(c,io.StringIO('{"id":1,"op":"acquisition_ready","ready":true}\n'),FailedOutput())
        self.assertEqual(dev.running,[False,True]);self.assertEqual(dev.global_actions,[])

    def test_post_read_status_refuses_faulted_or_stopped_sensor(self):
        c,dev=self.fixture()
        c.restart_acquisition(acquisition_ready=True,acquisition_id=7)
        self.assertEqual(c.check_acquisition(acquisition_id=7)['state'],'acquisition_checked')
        dev.running[0]=False
        with self.assertRaisesRegex(LoaderError,'acquisition rejected'):
            c.check_acquisition(acquisition_id=7)
        self.assertTrue(c.prepared and c._link.valid)
        self.assertTrue(dev.running[1]);self.assertEqual(dev.global_actions,[])

    def test_busy_cs_refuses_restart_and_fault_check_before_commands(self):
        c,dev=self.fixture(); dev.cs_high=False
        with self.assertRaisesRegex(LoaderError,'CS is low'):
            c.restart_acquisition(acquisition_ready=True,acquisition_id=1)
        self.assertEqual(dev.calls,[]);self.assertEqual(c.acquisition_id,-1)
        dev.cs_high=True
        c.restart_acquisition(acquisition_ready=True,acquisition_id=1)
        before=len(dev.calls);dev.cs_high=False
        with self.assertRaisesRegex(LoaderError,'CS is low'):
            c.check_acquisition(acquisition_id=1)
        self.assertEqual(len(dev.calls),before)
        self.assertTrue(dev.running[1]);self.assertEqual(dev.global_actions,[])

    def test_selection_after_start_stops_only_sensor_and_keeps_id_retryable(self):
        c,dev=self.fixture(); command=c._command
        def select_during_start(op,value):
            result=command(op,value)
            if (op,value)==(3,1): dev.cs_high=False
            return result
        c._command=select_during_start
        with self.assertRaisesRegex(LoaderError,'CS is low'):
            c.restart_acquisition(acquisition_ready=True,acquisition_id=7)
        self.assertEqual(c.acquisition_id,-1)
        self.assertEqual(dev.running,[False,True]);self.assertTrue(c.prepared and c._link.valid)
        c._command=command;dev.cs_high=True
        c.restart_acquisition(acquisition_ready=True,acquisition_id=7)
        self.assertEqual(c.acquisition_id,7);self.assertEqual(dev.global_actions,[])

    def test_selection_after_status_refuses_the_fault_check_receipt(self):
        c,dev=self.fixture()
        c.restart_acquisition(acquisition_ready=True,acquisition_id=0)
        samples=iter((1,0))
        c.tt.pins.uio2=lambda: next(samples)
        with self.assertRaisesRegex(LoaderError,'CS is low'):
            c.check_acquisition(acquisition_id=0)
        self.assertEqual(c.service_state,'acquiring')
        self.assertEqual(c.acquisition_id,0)
        self.assertTrue(dev.running[1]);self.assertEqual(dev.global_actions,[])

    def test_status_receipt_explicitly_does_not_validate_frames(self):
        c,dev=self.fixture()
        c.restart_acquisition(acquisition_ready=True,acquisition_id=0)
        result=c.check_acquisition(acquisition_id=0)
        self.assertFalse(result['frame_contents_verified'])
        self.assertEqual(result['check'],'single_status_sample')

    def test_detach_command_returns_without_waiting_for_eof(self):
        c,dev=self.fixture();output=io.StringIO()
        class OpenChannel:
            def __init__(self): self.reads=0
            def readline(self):
                self.reads+=1
                if self.reads>1: raise AssertionError('waited for input after detach')
                return '{"id":1,"op":"detach"}\n'
        stream=OpenChannel();run_service(c,stream,output)
        response=json.loads(output.getvalue())
        self.assertTrue(response['ok']);self.assertEqual(response['result']['state'],'detached')
        self.assertEqual(stream.reads,1);self.assertEqual(dev.running,[False,True])
        self.assertEqual(dev.global_actions,[]);self.assertFalse(c.prepared or c._link.valid)

    def test_micropython_stdin_disables_ctrl_c_and_restores_declared_character(self):
        from continuous import run_server
        for runner,restore in ((run_service,3),(run_server,-1)):
            c,dev=self.fixture();stream=io.StringIO();changes=[]
            runtime=ModuleType('micropython');runtime.kbd_intr=changes.append
            with patch.dict(sys.modules,{'micropython':runtime}), patch.object(sys,'stdin',stream), \
                    patch.object(sys.implementation,'name','micropython'):
                runner(c,stream,io.StringIO(),restore_interrupt_char=restore)
            self.assertEqual(changes,[-1,restore])
            self.assertTrue(dev.running[1]);self.assertEqual(dev.global_actions,[])

    def test_nonstdin_stream_does_not_change_micropython_interrupts(self):
        c,dev=self.fixture();changes=[]
        runtime=ModuleType('micropython');runtime.kbd_intr=changes.append
        with patch.dict(sys.modules,{'micropython':runtime}), patch.object(sys.implementation,'name','micropython'):
            run_service(c,io.StringIO(),io.StringIO())
        self.assertEqual(changes,[])

    def test_receipt_failure_after_start_invalidates_without_reset(self):
        c,dev=self.fixture()
        c.describe=lambda: (_ for _ in ()).throw(MemoryError('receipt allocation'))
        with self.assertRaisesRegex(LoaderError,'receipt allocation'):
            c.restart_acquisition(acquisition_ready=True,acquisition_id=0)
        self.assertFalse(c.prepared or c._link.valid)
        self.assertTrue(dev.running[1]);self.assertEqual(dev.global_actions,[])


if __name__=='__main__':unittest.main()
