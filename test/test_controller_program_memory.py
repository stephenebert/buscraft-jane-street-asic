# SPDX-License-Identifier: Apache-2.0
"""Bound image validation before allocation and I/O on a small controller heap."""
import hashlib
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'demo/asic-bringup'), str(ROOT / 'demo/asic-startup')]
from continuous import ContinuousLoader
from loader import Loader, LoaderError
from flex_host import Link
from routing_host import Link as RoutingLink, validate_routes


class OversizedImage(list):
    def __iter__(self):
        raise AssertionError('oversized sequence must be rejected before copying')


class CountingIterator:
    def __init__(self, capacity):
        self.capacity, self.reads = capacity, 0

    def __iter__(self):
        return self

    def __next__(self):
        self.reads += 1
        if self.reads > self.capacity + 1:
            raise AssertionError('image iterator consumed past its bounded limit')
        return 0


class ProgramMemoryTests(unittest.TestCase):
    def controller(self, cls=ContinuousLoader, profile='flex-v3'):
        controller = object.__new__(cls)
        controller.hardware_profile = profile
        controller.board_identity = 'memory validation fixture'
        controller.engine_index = 0
        controller.armed_at = None
        controller.image = {'program_word_count': 1, 'program_sha256': 'old'}
        calls = []
        controller.stop = lambda: calls.append('stop')
        controller._command = lambda op, value: calls.append((op, value))
        controller._routing_receipt = lambda: {}
        return controller, calls

    def test_oversized_sequences_fail_before_iteration_and_io(self):
        for cls in (Loader, ContinuousLoader):
            for profile, capacity in (('legacy-v1', 64), ('flex-v2', 128), ('flex-v3', 128)):
                with self.subTest(cls=cls.__name__, profile=profile):
                    controller, calls = self.controller(cls, profile)
                    with self.assertRaises(LoaderError):
                        controller.replace(OversizedImage([0] * (capacity + 1)))
                    self.assertEqual(calls, [])
                    if cls is ContinuousLoader:
                        self.assertIsNone(controller.image)

    def test_unbounded_iterators_stop_after_capacity_plus_one(self):
        for cls in (Loader, ContinuousLoader):
            for profile, capacity in (('legacy-v1', 64), ('flex-v3', 128)):
                with self.subTest(cls=cls.__name__, profile=profile):
                    controller, calls = self.controller(cls, profile)
                    image = CountingIterator(capacity)
                    with self.assertRaises(LoaderError):
                        controller.replace(image)
                    self.assertEqual(image.reads, capacity + 1)
                    self.assertEqual(calls, [])
                    if cls is ContinuousLoader:
                        self.assertIsNone(controller.image)

    def test_invalid_images_invalidate_receipt_without_io(self):
        for image in ([], [True], [-1], [65536], [1.0], ['0'], [0] * 129):
            with self.subTest(image=image[:2]):
                controller, calls = self.controller()
                with self.assertRaises(LoaderError):
                    controller.replace(image)
                self.assertIsNone(controller.image)
                self.assertEqual(calls, [])
                with self.assertRaisesRegex(LoaderError, 'program image'):
                    controller.describe()

    def test_valid_generator_and_maximum_images_keep_order(self):
        for profile, capacity in (('legacy-v1', 64), ('flex-v3', 128)):
            controller, calls = self.controller(Loader, profile)
            receipt = controller.replace(word for word in range(capacity))
            expected = ['stop', (3, 2), (0, 0)]
            for word in range(capacity):
                expected.extend(((1, word & 255), (2, word >> 8)))
            self.assertEqual(calls, expected)
            self.assertEqual(receipt['words_loaded'], capacity)

    def test_input_is_frozen_before_io_and_hash_matches_written_words(self):
        controller, calls = self.controller()
        words = [0x1234, 0xabcd]

        def stop():
            calls.append('stop')
            words[:] = [0xffff]

        controller.stop = stop
        receipt = controller.replace(words)
        self.assertEqual(calls, ['stop', (3, 2), (0, 0), (1, 0x34), (2, 0x12), (1, 0xcd), (2, 0xab)])
        self.assertEqual(receipt['words_loaded'], 2)
        self.assertEqual(receipt['program_word_count'], 2)
        self.assertEqual(receipt['program_sha256'], hashlib.sha256(bytes.fromhex('1234abcd')).hexdigest())

    def test_portable_peer_images_are_bounded_before_copy_and_io(self):
        calls = []
        link = Link(lambda value: calls.append(value), lambda: 0,
                    lambda count: calls.append(count))
        peer = link.engine(1)
        with self.assertRaises(ValueError):
            peer.replace(OversizedImage([0] * 129))
        words = CountingIterator(128)
        with self.assertRaises(ValueError):
            peer.replace(words)
        self.assertEqual(words.reads, 129)
        self.assertEqual(calls, [])
        self.assertTrue(link.valid)

    def test_start_peer_rejects_unbounded_image_without_invalidating_link(self):
        controller = object.__new__(ContinuousLoader)
        controller.hardware_profile = 'flex-v3'
        controller.engine_index = 0
        controller.armed_at = None
        controller.finished = False
        calls = []
        controller._link = Link(lambda value: calls.append(value), lambda: 0,
                                lambda count: calls.append(count))
        words = CountingIterator(128)
        with self.assertRaises(LoaderError):
            controller.start_peer(1, words, pin_mapping=(4, 5, 6, 7), writable_mask=1)
        self.assertEqual(words.reads, 129)
        self.assertEqual(calls, [])
        self.assertTrue(controller._link.valid)

    def test_portable_peer_freezes_valid_generator_before_io(self):
        peer = Link(lambda value: None, lambda: 0, lambda count: None).engine(1)
        calls = []
        words = [0x1234, 0xabcd]
        def stop():
            words[:] = [0]
            calls.append('stop')
        peer.stop = stop
        peer._command = lambda op, value: calls.append((op, value))
        receipt = peer.replace(word for word in words)
        self.assertEqual(receipt['words_loaded'], 2)
        self.assertEqual(calls, ['stop', (3, 2), (0, 0), (1, 0x34), (2, 0x12), (1, 0xcd), (2, 0xab)])

    def test_route_iterators_are_bounded_before_io(self):
        calls = []
        link = RoutingLink(lambda value: calls.append(value), lambda: 0,
                           lambda count: calls.append(count))
        for validate in (validate_routes, link.engine(0).configure_pins):
            with self.subTest(validate=validate.__name__):
                with self.assertRaises(ValueError):
                    validate(OversizedImage([0] * 5), 0)
                mapping = CountingIterator(4)
                with self.assertRaises(ValueError):
                    validate(mapping, 0)
                self.assertEqual(mapping.reads, 5)
        self.assertEqual(calls, [])
        self.assertTrue(link.valid)

    def test_exact_route_generator_and_read_only_aliases_still_valid(self):
        self.assertEqual(validate_routes((pin for pin in (2, 0, 1, 3)), 4), ((2, 0, 1, 3), 4))
        self.assertEqual(validate_routes(iter((0, 0, 2, 3)), 4), ((0, 0, 2, 3), 4))


if __name__ == '__main__':
    unittest.main()
