# SPDX-License-Identifier: Apache-2.0
"""Shared data instructions and banked loader on public RTL pins."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "demo/asic-bringup"), str(ROOT / "demo/asic-startup"), str(ROOT / "test")]
from diagnostic_host import WIDE_IDENTITY, SRAM_IDENTITY, WideLink, SramLink
from experiments.identity_host.run import RTL
from flex_host import AckTimeout, HostError
from loader import Loader, LoaderError, SDK_REVISION
from service_sdk_facade import Board
from service import ContinuousService
from clock_profiles import SIMULATION
from tools.reply_sequence import image as sensor_image
from tools import protocol_program as isa
from tools.diagnostic_upload import upload_verified_program
from tools.hardware_profile import PROFILES, QUAD, WIDE, SRAM, profile
from tools.program_upload import upload_program
from tools.sram_simulation import bind_fixture

SHARED = isa.SHARED_INSTRUCTION_SET


def program(*words):
    assembler = isa.Assembler(WIDE, instruction_set=SHARED)
    assembler.emit(*words)
    return assembler.finish()


class QuadFirmwareTests(unittest.TestCase):
    def test_shared_encoding_and_isa_boundaries(self):
        for operation, base in ((isa.data_load, 0x4C00), (isa.data_store, 0x4E00)):
            for address in range(512):
                self.assertEqual(program(operation(address), isa.halt()).words, [base + address, 0])
            for bad in (-1, 512, True, False, 0.0, "0", None):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    operation(bad)
        for hardware in PROFILES:
            if hardware not in (QUAD, WIDE):
                with self.assertRaises(ValueError):
                    isa.Assembler(hardware, instruction_set=SHARED)
            for word in (0x4C00, 0x4DFF, 0x4E00, 0x4FFF):
                with self.assertRaisesRegex(ValueError, "reserved"):
                    isa.validate_words([word, 0], hardware)
        for word in (0x4A01, 0x4B00, 0x4BFF):
            with self.assertRaisesRegex(ValueError, "reserved"):
                program(word, 0)
        for hardware in (SRAM, WIDE):
            with self.assertRaisesRegex(ValueError, "reserved"):
                isa.validate_words([0x4C00, 0], hardware, instruction_set=isa.EDGE_INSTRUCTION_SET)

    def test_equal_capacity_does_not_authorize_cross_upload(self):
        for hardware, wrong in ((SRAM, WIDE_IDENTITY), (WIDE, SRAM_IDENTITY)):
            engine = Mock(hardware_profile=hardware)
            engine.identify.return_value = dict(wrong)
            with self.assertRaisesRegex(ValueError, "unsupported"):
                upload_program(engine, isa.Program([0], {}))
            engine.replace.assert_not_called()
        engine = Mock(hardware_profile=WIDE)
        engine.identify.return_value = dict(WIDE_IDENTITY)
        engine.replace_verified.return_value = dict(
            identity=dict(SRAM_IDENTITY), words_loaded=2, words_verified=2,
            slots_verified=512, invalid_tail_verified=510)
        with self.assertRaisesRegex(RuntimeError, "readback"):
            upload_verified_program(engine, program(isa.data_load(0), 0), hardware_instruction_set=SHARED)

    def test_bad_engine_and_bank_timeout_do_not_send_a_payload(self):
        writes = []
        link = WideLink(writes.append, lambda: 0, lambda clocks: None, ack_clocks=4)
        for bad in (-1, 4, True, 1.0):
            with self.assertRaises(ValueError):
                link.engine(bad)
        with self.assertRaises(ValueError):
            SramLink(writes.append, lambda: 0, lambda clocks: None).engine(2)
        self.assertFalse(writes)
        with self.assertRaises(AckTimeout):
            link.engine(3).stop()
        self.assertEqual(writes, [0xFE, 0xFF])
        with self.assertRaises(HostError):
            link.engine(0).status()
        with self.assertRaisesRegex(LoaderError, "identity-readback"):
            Loader(None, None, None, board_identity="test", hardware_profile=WIDE,
                   design_profile=WIDE, program_verification="ack-only")

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus required")
    def test_pin_upload_verify_and_shared_word_between_banks(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            bench, sources = bind_fixture(ROOT, ROOT / "test/sensor_service_bridge.v", folder, WIDE)
            binary = folder / "quad.vvp"
            subprocess.run(["iverilog", "-g2012", "-DFUNCTIONAL", "-Psensor_service_bridge.PERIOD=20",
                            "-s", "sensor_service_bridge", "-o", binary,
                            *sources, bench], check=True)
            rtl = RTL(shutil.which("vvp"), binary, folder)
            try:
                link = WideLink(lambda ui: rtl.call(0, ui), lambda: rtl.call(2)[0],
                                lambda clocks: rtl.call(1, clocks))
                for index in (3, 2, 0, 1, 3):
                    engine = link.engine(index)
                    spec = profile(WIDE, index)
                    routes = engine.read_routes()
                    self.assertEqual(routes["mapping"], spec["pin_mapping"])
                    self.assertEqual(routes["writable_mask"], spec["writable_mask"])
                    self.assertEqual(engine.identify(), dict(WIDE_IDENTITY))

                writer, reader = link.engine(3), link.engine(1)
                image = program(isa.acc_load(0xA5), isa.rx_from_acc(), isa.acc_load(0x53),
                                isa.data_store(511), isa.halt())
                receipt = upload_verified_program(writer, image, hardware_instruction_set=SHARED)
                self.assertEqual(receipt["transport_receipt"]["slots_verified"], 512)
                self.assertEqual(receipt["transport_receipt"]["engine"], 3)
                for index in range(3):
                    self.assertEqual(link.engine(index).read_instruction(0), {"valid": False, "word": 0})
                reader.replace(program(isa.data_load(511), isa.pause(), isa.rx_from_acc(),
                                       isa.pause(), isa.halt()).words)
                writer.start()
                rtl.call(1, 20)
                self.assertTrue(writer.status()["done"])
                reader.start()
                for expected in (0xA5, 0x53):
                    rtl.call(1, 20)
                    self.assertTrue(reader.status()["paused"])
                    self.assertEqual(reader.snapshot(), expected)
                    self.assertTrue(writer.status()["done"])
                    reader.resume()
                rtl.call(1, 20)
                self.assertTrue(reader.status()["done"])

                # The board adapter takes ownership through a new reset. Its
                # engine views must agree with the direct host on every bank.
                board = Board(rtl.call)
                loader = Loader(board, board.design, board.sleep_ms,
                                board_identity="simulated public pins", sdk_revision=SDK_REVISION,
                                compatible_board=True, exclusive_controls=True,
                                hardware_profile=WIDE, design_profile=WIDE,
                                engine=2, pin_mapping=(0, 1, 2, 3), writable_mask=0)
                self.assertEqual(loader.identify(), dict(WIDE_IDENTITY))
                for index in (0, 3, 1, 2):
                    spec = profile(WIDE, index)
                    loader.select_engine(index, pin_mapping=spec["pin_mapping"],
                                         writable_mask=spec["writable_mask"])
                    self.assertEqual(loader.read_routes()["writable_mask"], spec["writable_mask"])
                loader.close()
                self._check_service(rtl)
            finally:
                rtl.close()

    def _check_service(self, rtl):
        board = Board(rtl.call)
        service = ContinuousService(
            board, board.design, board.sleep_ms, board.sleep_us, board.ticks_us, board.ticks_diff,
            clock_profile=SIMULATION, board_identity="simulated public pins", sdk_revision=SDK_REVISION,
            compatible_board=True, exclusive_controls=True, hardware_profile=WIDE, design_profile=WIDE,
            engine=3, pin_mapping=(4, 5, 6, 7), writable_mask=1)
        try:
            rtl.call(8, 1 << 6)  # Keep CS high on the upper-bank sensor.
            image = sensor_image(clock_mhz=50, hardware_profile=WIDE)
            self.assertEqual(image["clock"]["watchdog_units"], 160)
            self.assertEqual(service.frequency_hz, 50_000_000)
            with self.assertRaisesRegex(LoaderError, "frequency_hz"):
                service.load_image(sensor_image(clock_mhz=40, hardware_profile=WIDE))
            # Engine 1 holds pad 4 until it explicitly yields it to engine 3.
            with self.assertRaisesRegex(LoaderError, "rejected"):
                service.load_image(image)
            service.stop_peer(1, release_routes=True)
            loaded = service.load_image(image)
            self.assertEqual(loaded["engine"], 3)
            self.assertEqual(loaded["slots_verified"], 512)
            self.assertEqual(service.start()["state"], "running")
            monitor = program(isa.data_load(511), isa.jump(0, WIDE))
            receipt = service.start_peer(2, monitor.words, frequency_hz=50_000_000,
                                         pin_mapping=(4, 5, 6, 7), writable_mask=0)
            self.assertEqual(receipt["engine"], 2)
            self.assertTrue(service._link.engine(2).status()["running"])
            self.assertTrue(service._link.engine(3).status()["running"])
            service.stop_peer(2)
            self.assertFalse(service._link.engine(2).status()["running"])
            self.assertTrue(service._link.engine(3).status()["running"])
        finally:
            service.shutdown_all()
