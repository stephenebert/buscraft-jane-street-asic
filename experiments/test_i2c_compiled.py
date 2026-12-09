import json
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from benchmark_i2c import compiled_result, encode_capture
from i2c_agreement import analyze, fragmentation_trace, write_trace


@unittest.skipUnless(shutil.which("c++"), "C++17 compiler unavailable")
class CompiledTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix="i2c-compiled-test-")
        cls.executable = Path(cls.directory.name) / "bank"
        subprocess.run(["c++", "-std=c++17", "-O3", "-Wall", "-Wextra", "-pedantic",
                        str(Path(__file__).with_name("i2c_bank.cpp")), "-o", str(cls.executable)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def check_case(self, changes, end, maximum):
        expected = analyze(changes, maximum, method="bank")
        compiled_result(encode_capture(changes, end), maximum, 3, 0.00001, self.executable, expected)

    def test_directed_fixtures(self):
        for maximum in (1, 8, 64):
            self.check_case([], maximum, maximum)
            for changes, end in (write_trace(maximum, 1), write_trace(maximum, 1, True),
                                 fragmentation_trace(maximum, 1)):
                self.check_case(changes, end, maximum)

    def test_seeded_random(self):
        rng = random.Random(1909)
        for _ in range(60):
            maximum, tick, changes = rng.choice((1, 4, 8, 64)), 0, []
            for _ in range(50):
                tick += rng.randint(1, maximum + 2)
                changes.append((tick, (rng.randrange(2), rng.randrange(2))))
            self.check_case(changes, tick + maximum, maximum)

    def test_invalid_tail(self):
        path = Path(self.directory.name) / "short.capture"
        path.write_bytes(encode_capture([(5, (1, 0))], 6))
        result = subprocess.run([str(self.executable), str(path), "8", "3", "0.00001"],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("stable tail", result.stderr)


if __name__ == "__main__":
    unittest.main()
