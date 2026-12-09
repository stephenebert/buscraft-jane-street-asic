import struct
import unittest

from benchmark_i2c import HEADER, decode_capture, encode_capture, execute, window_peak


class CaptureTests(unittest.TestCase):
    def test_round_trip_and_end_observation(self):
        changes = [(0, (1, 0)), (4, (1, 1))]
        data = encode_capture(changes, 12)
        self.assertEqual(decode_capture(data, 8), (changes, 12, 10))
        self.assertEqual(len(data), 24 + 2 * 9)
        self.assertEqual(execute(data, 8, "grouped")["events"],
                         [(0, 15, "start", None), (4, 15, "stop", None)])

    def test_short_tail_rejected(self):
        with self.assertRaises(ValueError):
            decode_capture(encode_capture([(10, (1, 0))], 17), 8)

    def test_corrupt_capture_rejected(self):
        data = encode_capture([(0, (1, 0))], 8)
        for broken in (data[:-1], b"bad", b"BADMAGIC" + data[8:], data[:-1] + b"\x04"):
            with self.assertRaises(ValueError):
                decode_capture(broken, 8)
        duplicate = HEADER.pack(b"I2CTR01\0", 10, 2, 20) + struct.pack("<QBQB", 0, 2, 0, 3)
        with self.assertRaises(ValueError):
            decode_capture(duplicate, 8)

    def test_window_count_expires_at_boundary(self):
        self.assertEqual(window_peak([(0, (1, 0)), (1, (0, 0)), (3, (1, 0))], 3), 2)


if __name__ == "__main__":
    unittest.main()
