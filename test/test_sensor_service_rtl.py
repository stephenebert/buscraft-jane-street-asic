# SPDX-License-Identifier: Apache-2.0
"""ContinuousService + SDK-shaped facade + unchanged production public-pin RTL.

PATH must provide iverilog/vvp. This is a simulation, not board qualification.
BUSCRAFT_ADAPTER_OUTPUT optionally retains traces in a new output directory.
"""
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'demo/asic-bringup'),str(ROOT/'demo/asic-startup'),str(ROOT/'test')]
from service import ContinuousService, image_digest, run_service
from loader import LoaderError, SDK_REVISION
from clock_profiles import DEFAULT, EXPERIMENTAL
from service_sdk_facade import Board
from experiments.identity_host.run import RTL
from tools.protocol_program import EDGE_INSTRUCTION_SET, edge_shift, halt, limit
from tools.reply_sequence import image, HEALTHY_FAULT_RECOVERY
from tools.uart_program import uart_program


@unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'), 'Icarus iverilog/vvp required on PATH')
class SensorServiceRTLTests(unittest.TestCase):
    def test_edge_reload_recovers_only_a_stopped_faulted_engine(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            binary = folder/'edge.vvp'
            subprocess.run(['iverilog', '-g2012', '-s', 'sensor_service_bridge',
                            '-Psensor_service_bridge.PERIOD=50', '-o', str(binary),
                            *(str(ROOT/'src'/f) for f in ('flex_core.v', 'flex_loader.v', 'flex_top.v')),
                            str(ROOT/'test/sensor_service_bridge.v')], check=True, capture_output=True)
            rtl = RTL(shutil.which('vvp'), binary, folder)
            try:
                board = Board(rtl.call)
                service = ContinuousService(board, board.design, board.sleep_ms, board.sleep_us,
                    board.ticks_us, board.ticks_diff, clock_profile=DEFAULT,
                    board_identity='SIMULATED SDK-shaped public RTL facade', sdk_revision=SDK_REVISION,
                    compatible_board=True, exclusive_controls=True, hardware_profile='flex-v3',
                    design_profile='flex-v3', engine=1, pin_mapping=(4, 5, 6, 7), writable_mask=1)
                rtl.call(8, 1 << 6)  # CS high with no edge on SCLK.
                words = [limit(64), edge_shift(1, 1, 0), halt()]
                candidate = dict(hardware_profile='flex-v3', instruction_set=EDGE_INSTRUCTION_SET,
                    clock=dict(frequency_hz=20_000_000), writable_mask=1, word_count=len(words),
                    words=words, image_encoding='uint16-little-endian', image_sha256=image_digest(words))
                service.load_image(candidate)
                service.start_peer(0, [0x3000], frequency_hz=20_000_000,
                                   pin_mapping=(0, 1, 2, 3), writable_mask=1)
                global_actions = list(board.global_actions)
                selected, peer = service._link.engine(1), service._link.engine(0)
                for error in ('fault', 'loader_error'):
                    with self.subTest(error=error):
                        if error == 'fault':
                            service.start()
                            board.sleep_us(900)  # Expires the watchdog waiting for SCLK.
                        else:
                            with self.assertRaises(LoaderError):  # Peer owns physical pin zero.
                                service.configure_pins((0, 5, 6, 7), 1)
                        state = selected.status()
                        self.assertTrue(state[error])
                        self.assertFalse(state['running'] or state['paused'])
                        frames, commands = len(board.frames), len(board.commands)
                        receipt = service.load_image(candidate)
                        self.assertEqual(board.frames[frames], (1, 3, 1))
                        self.assertTrue(all(e == 1 for e, _, _ in board.frames[frames:]))
                        self.assertEqual(board.commands[commands], (1, 3, 0))
                        self.assertEqual(receipt['slots_verified'], 128)
                        self.assertEqual(receipt['image_sha256'], candidate['image_sha256'])
                        state = selected.status()
                        self.assertFalse(any(state[k] for k in ('running', 'paused', 'fault', 'loader_error')))
                        self.assertTrue(peer.status()['running'])
                        self.assertEqual(board.global_actions, global_actions)

                # A rejected command can latch loader_error while the program still runs.
                service.start()
                with self.assertRaises(LoaderError):
                    service._command(3, 0xff)
                state = selected.status()
                self.assertTrue(state['running'] and state['loader_error'])
                frames = len(board.frames)
                prior = service.describe()
                with self.assertRaisesRegex(LoaderError, 'explicitly stop'):
                    service.load_image(candidate)
                self.assertEqual(board.frames[frames:], [(1, 3, 1)])
                self.assertEqual(service.describe(), prior)
                self.assertTrue(selected.status()['running'])
                self.assertTrue(peer.status()['running'])
                self.assertEqual(board.global_actions, global_actions)
            finally:
                rtl.close()

    def exercise(self, mhz, restart, folder):
        folder.mkdir()
        binary = folder/'sensor.vvp'
        subprocess.run(['iverilog','-g2012','-s','sensor_service_bridge',
                        '-Psensor_service_bridge.PERIOD=%d'%(1000//mhz),'-o',str(binary),
                        *(str(ROOT/'src'/f) for f in ('flex_core.v','flex_loader.v','flex_top.v')),
                        str(ROOT/'test/sensor_service_bridge.v')], check=True, capture_output=True)
        rtl = RTL(shutil.which('vvp'), binary, folder)
        board = Board(rtl.call, io_clocks=1)
        c = None
        try:
            c = ContinuousService(board, board.design, board.sleep_ms, board.sleep_us,
                    board.ticks_us, board.ticks_diff,
                    clock_profile=DEFAULT if mhz == 20 else EXPERIMENTAL,
                    board_identity='SIMULATED SDK-shaped public RTL facade',sdk_revision=SDK_REVISION,
                    compatible_board=True,exclusive_controls=True,hardware_profile='flex-v3',
                    design_profile='flex-v3',pin_mapping=(0,1,2,3),writable_mask=1)
            wrong = image(clock_mhz=40 if mhz == 20 else 20)
            before = len(board.frames)
            with self.assertRaisesRegex(LoaderError,'frequency_hz'):
                c.load_image(wrong)
            self.assertEqual(len(board.frames),before)
            sensor = image(clock_mhz=mhz)
            receipt = c.load_image(sensor)
            self.assertEqual(receipt['image_sha256'], sensor['image_sha256'])
            self.assertEqual(receipt['slots_verified'],128)
            peer = uart_program(b'B',128*(mhz//20),'flex-v3'); peer[-1] = 0x3001
            c.start_peer(1,peer,frequency_hz=mhz*1000000,pin_mapping=(4,5,6,7),writable_mask=1)
            c.start()
            actions = list(board.global_actions)
            def read_sensor():
                rtl.call(8,4); board.sleep_us(5)
                rtl.call(8,0); board.sleep_us(4)
                word = 0
                for _ in range(32):
                    pins = rtl.call(2)
                    self.assertTrue(pins[2] & 1, 'SO must be driven at every sample')
                    word = word << 1 | (pins[1] & 1)
                    rtl.call(8,2); board.sleep_us(4)
                    rtl.call(8,0); board.sleep_us(4)
                rtl.call(8,4); board.sleep_us(5)
                self.assertFalse(rtl.call(2)[2] & 1,'sensor SO must release after CS high')
                return word
            diagnostic = [read_sensor() for _ in range(5)]
            self.assertEqual(diagnostic, list(HEALTHY_FAULT_RECOVERY)+[HEALTHY_FAULT_RECOVERY[-1]]*2)
            before = len(board.frames)
            with self.assertRaisesRegex(LoaderError,'acquisition_ready'):
                c.restart_acquisition(acquisition_ready=False,acquisition_id=1)
            self.assertEqual(len(board.frames),before)
            command_before = len(board.commands)
            if restart:
                armed = c.restart_acquisition(acquisition_ready=True,acquisition_id=1)
                self.assertEqual(armed['state'],'acquiring')
                self.assertEqual(board.commands[command_before:],[(0,3,0),(0,3,1)])
                self.assertEqual(len(board.frames)-before,6)
                self.assertEqual(board.global_actions,actions)
            acquisition = [read_sensor() for _ in range(3)]
            self.assertEqual(acquisition,list(HEALTHY_FAULT_RECOVERY) if restart else [HEALTHY_FAULT_RECOVERY[-1]]*3)
            if restart:
                self.assertEqual(c.check_acquisition(acquisition_id=1)['state'],'acquisition_checked')
                # A selection held beyond the firmware watchdog must fail the
                # post-read acceptance check, even with an externally biased SO.
                rtl.call(8,0); board.sleep_us(850); rtl.call(8,4)
                with self.assertRaisesRegex(LoaderError,'sensor stopped, paused or faulted'):
                    c.check_acquisition(acquisition_id=1)
                c.restart_acquisition(acquisition_ready=True,acquisition_id=2)
                self.assertEqual(read_sensor(),HEALTHY_FAULT_RECOVERY[0])
                self.assertEqual(c.check_acquisition(acquisition_id=2)['state'],'acquisition_checked')
            self.assertTrue(c._link.engine(1).status()['running'])
            output = io.StringIO()
            # Explicit readiness is required even through the raw harness channel.
            run_service(c,io.StringIO('{"id":2,"op":"acquisition_ready","ready":false}\n'),output)
            self.assertFalse(json.loads(output.getvalue())['ok'])
            self.assertEqual(board.global_actions,actions)
            self.assertEqual(board.commands[-1],(0,3,0))
            self.assertTrue(board.is_auto_clocking); self.assertEqual(board.rst_n(),1)
            self.assertEqual(board.uio_oe_pico.value,0)
            rtl.call(1,5000)  # peer continues after channel EOF/detach
            self.assertEqual(rtl.call(2)[2],16)
            return dict(clock_mhz=mhz,restart=restart,diagnostic=diagnostic,acquisition=acquisition,
                        loader_commands=len(board.commands),scope='SDK-shaped facade and public RTL; no board measurement')
        finally:
            rtl.close()

    def test_fault_reload_routes_and_busy_selection_preserve_the_peer(self):
        requested = os.environ.get('BUSCRAFT_ADAPTER_OUTPUT')
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(requested + '-recovery') if requested else Path(temporary)/'rtl'
            out.mkdir(parents=True, exist_ok=False)
            sources = ['src/flex_core.v','src/flex_loader.v','src/flex_top.v',
                       'demo/asic-bringup/service.py','test/test_sensor_service_rtl.py',
                       'test/service_sdk_facade.py','test/sensor_service_bridge.v']
            hashes={n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in sources}
            results=[]
            for mhz in (20,40):
                folder=out/('%dmhz'%mhz);folder.mkdir()
                binary=folder/'sensor.vvp'
                subprocess.run(['iverilog','-g2012','-s','sensor_service_bridge',
                    '-Psensor_service_bridge.PERIOD=%d'%(1000//mhz),'-o',str(binary),
                    *(str(ROOT/'src'/f) for f in ('flex_core.v','flex_loader.v','flex_top.v')),
                    str(ROOT/'test/sensor_service_bridge.v')],check=True,capture_output=True)
                rtl=RTL(shutil.which('vvp'),binary,folder)
                board=Board(rtl.call,io_clocks=1)
                try:
                    c=ContinuousService(board,board.design,board.sleep_ms,board.sleep_us,
                        board.ticks_us,board.ticks_diff,
                        clock_profile=DEFAULT if mhz==20 else EXPERIMENTAL,
                        board_identity='SIMULATED SDK-shaped public RTL facade',sdk_revision=SDK_REVISION,
                        compatible_board=True,exclusive_controls=True,hardware_profile='flex-v3',
                        design_profile='flex-v3',pin_mapping=(0,1,2,3),writable_mask=1)
                    sensor=image(clock_mhz=mhz);c.load_image(sensor)
                    peer=uart_program(b'B',128*(mhz//20),'flex-v3');peer[-1]=0x3001
                    # A rejected cross-engine reservation is latched. A corrected
                    # retry must clear only that stopped peer's error.
                    with self.assertRaises(LoaderError):
                        c.start_peer(1,peer,frequency_hz=mhz*1000000,
                                     pin_mapping=(0,5,6,7),writable_mask=1)
                    self.assertTrue(c._link.engine(1).status()['loader_error'])
                    c.start_peer(1,peer,frequency_hz=mhz*1000000,
                                 pin_mapping=(4,5,6,7),writable_mask=1)
                    self.assertFalse(c._link.engine(1).status()['loader_error'])
                    actions=list(board.global_actions)
                    before=len(board.commands)
                    with self.assertRaisesRegex(LoaderError,'peer is running'):
                        c.start_peer(1,peer,frequency_hz=mhz*1000000,
                                     pin_mapping=(4,5,6,7),writable_mask=1)
                    self.assertEqual(len(board.commands),before)
                    c.start()
                    rtl.call(8,0);board.sleep_us(850);rtl.call(8,4)
                    self.assertTrue(c._link.engine(0).status()['fault'])
                    with self.assertRaises(LoaderError): c.identify()
                    c.load_image(sensor)  # STOP before identify recovers execution fault
                    self.assertFalse(c._link.engine(0).status()['fault'])
                    self.assertTrue(c._link.engine(1).status()['running'])
                    with self.assertRaises(LoaderError):
                        c.configure_pins((4,1,2,3),1)
                    self.assertTrue(c._link.engine(0).status()['loader_error'])
                    c.load_image(sensor)
                    self.assertFalse(c._link.engine(0).status()['loader_error'])
                    c.start()
                    rtl.call(8,0)
                    before=len(board.commands)
                    with self.assertRaisesRegex(LoaderError,'CS is low'):
                        c.restart_acquisition(acquisition_ready=True,acquisition_id=1)
                    self.assertEqual(len(board.commands),before)
                    rtl.call(8,4)
                    c.restart_acquisition(acquisition_ready=True,acquisition_id=1)
                    rtl.call(8,0)
                    with self.assertRaisesRegex(LoaderError,'CS is low'):
                        c.check_acquisition(acquisition_id=1)
                    rtl.call(8,4)
                    checked=c.check_acquisition(acquisition_id=1)
                    self.assertFalse(checked['frame_contents_verified'])
                    # Select after the restart command but before its final
                    # sample. This is an actual RTL pin change, not a fake status.
                    original=c._command
                    def select_after_start(op,value):
                        answer=original(op,value)
                        if (op,value)==(3,1): rtl.call(8,0)
                        return answer
                    c._command=select_after_start
                    with self.assertRaisesRegex(LoaderError,'CS is low'):
                        c.restart_acquisition(acquisition_ready=True,acquisition_id=2)
                    self.assertEqual(c.acquisition_id,1)
                    self.assertFalse(c._link.engine(0).status()['running'])
                    self.assertTrue(c._link.engine(1).status()['running'])
                    c._command=original;rtl.call(8,4)
                    c.restart_acquisition(acquisition_ready=True,acquisition_id=2)
                    self.assertEqual(board.global_actions,actions)
                    output=io.StringIO()
                    run_service(c,io.StringIO('{"id":1,"op":"detach"}\n'),output)
                    self.assertTrue(json.loads(output.getvalue())['ok'])
                    self.assertTrue(c._link.valid is False)
                    self.assertEqual(rtl.call(2)[2]&1,0)
                    self.assertEqual(rtl.call(2)[2]&16,16)
                    self.assertEqual(board.global_actions,actions)
                    results.append(dict(clock_mhz=mhz,cases=[
                        'conflicting_peer_route_retry','running_peer_not_replaced',
                        'watchdog_fault_reload_after_identify_refusal','selected_loader_error_reload',
                        'busy_cs_restart_refused',
                        'busy_cs_fault_check_refused','post_start_selection_stops_sensor',
                        'post_start_failure_id_retry','explicit_detach_preserves_peer']))
                    # A fresh controller is an explicit global startup. Before
                    # custom sensor mapping, release the reset peer reservations.
                    c=ContinuousService(board,board.design,board.sleep_ms,board.sleep_us,
                        board.ticks_us,board.ticks_diff,
                        clock_profile=DEFAULT if mhz==20 else EXPERIMENTAL,
                        board_identity='SIMULATED SDK-shaped public RTL facade',sdk_revision=SDK_REVISION,
                        compatible_board=True,exclusive_controls=True,hardware_profile='flex-v3',
                        design_profile='flex-v3',pin_mapping=(5,0,2,7),writable_mask=1)
                    actions=list(board.global_actions)
                    released=c.stop_peer(1,release_routes=True)
                    self.assertEqual(released['writable_mask'],0)
                    c.load_image(sensor)
                    c.start_peer(1,peer,frequency_hz=mhz*1000000,
                                 pin_mapping=(4,1,6,3),writable_mask=1)
                    c.start()
                    self.assertEqual(c.read_routes()['mapping'],(5,0,2,7))
                    self.assertTrue(c._link.engine(1).status()['running'])
                    observed=[]
                    for frame in HEALTHY_FAULT_RECOVERY:
                        rtl.call(8,4);board.sleep_us(5)
                        rtl.call(8,0);board.sleep_us(4)
                        word=0
                        for _ in range(32):
                            pins=rtl.call(2);self.assertTrue(pins[2]&32)
                            word=(word<<1)|((pins[1]>>5)&1)
                            rtl.call(8,1);board.sleep_us(4)
                            rtl.call(8,0);board.sleep_us(4)
                        rtl.call(8,4);board.sleep_us(5)
                        observed.append(word)
                    self.assertEqual(observed,list(HEALTHY_FAULT_RECOVERY))
                    self.assertEqual(board.global_actions,actions)
                    c.close()
                    results.append(dict(clock_mhz=mhz,cases=['custom_route_staging'],frames=observed))
                finally:
                    rtl.close()
            self.assertEqual(hashes,{n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in sources})
            (out/'result.json').write_text(json.dumps(dict(status='passed',results=results,sources=hashes,
                scope='CPython plus SDK-shaped facade and actual public RTL; sampled CS is not a bus lock'),indent=2)+'\n')

    def test_sensor_restart_and_no_restart_control_at_both_explicit_clocks(self):
        requested = os.environ.get('BUSCRAFT_ADAPTER_OUTPUT')
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(requested) if requested else Path(temporary)/'rtl'
            out.mkdir(parents=True,exist_ok=False)
            sources = ['src/flex_core.v','src/flex_loader.v','src/flex_top.v',
                       'demo/asic-startup/startup.py','demo/asic-bringup/loader.py',
                       'demo/asic-bringup/continuous.py','demo/asic-bringup/service.py',
                       'demo/asic-bringup/clock_profiles.py','demo/asic-bringup/flex_host.py',
                       'demo/asic-bringup/hardware_identity.py', 'demo/asic-bringup/diagnostic_host.py','demo/asic-bringup/routing_host.py',
                       'tools/reply_sequence.py','tools/uart_program.py','tools/protocol_program.py',
                       'tools/hardware_profile.py','experiments/identity_host/run.py',
                       'test/service_sdk_facade.py','test/sensor_service_bridge.v',
                       'test/test_sensor_service_rtl.py']
            hashes = {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in sources}
            results = []
            for mhz in (20,40):
                paths=[]
                for restart in (False,True):
                    folder=out/('%dmhz-%s'%(mhz,'restart' if restart else 'no-restart'))
                    results.append(self.exercise(mhz,restart,folder)); paths.append(folder/'pins.csv')
                # UART output must match at every core cycle in both runs,
                # including around restart and after sensor detach. Global peer
                # execution starts at the same cycle; STOP/START adds clocks only.
                with paths[0].open() as a, paths[1].open() as b:
                    count=0; transitions=0; previous=None
                    for left,right in zip(csv.DictReader(a),csv.DictReader(b)):
                        x,y=int(left['uio_out'])&16,int(right['uio_out'])&16
                        self.assertEqual(x,y,'UART changed at cycle '+left['cycle'])
                        self.assertEqual(int(left['uio_oe'])&16,int(right['uio_oe'])&16)
                        if previous is not None and x!=previous: transitions+=1
                        previous=x; count+=1
                    self.assertGreater(transitions,20)
                results.append(dict(clock_mhz=mhz,uart_equal_core_cycles=count,uart_transitions=transitions))
            self.assertEqual(hashes, {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
                                      for name in sources}, 'source changed during RTL test')
            (out/'result.json').write_text(json.dumps(dict(status='passed',results=results,sources=hashes,
                scope='CPython, SDK-shaped facade, public-pin zero-delay RTL; no physical board, actual SDK, MicroPython VM or latency qualification'),indent=2)+'\n')


if __name__ == '__main__': unittest.main()
