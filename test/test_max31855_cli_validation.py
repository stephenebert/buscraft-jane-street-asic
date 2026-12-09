"""Compile the complete generated main; stop at the first IIO helper call.

The source/header fixture is already retained in the tracked repair archive.
The tiny native compatibility headers declare no Linux behavior. IIO helpers
are deliberate tripwires: malformed options must be rejected before any of
those calls. No sysfs, device, simulator or Docker dependency is used here.
"""
import ctypes
import hashlib
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

from experiments.max31855_fault_display import build

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "results/max31855_repair_evidence.tar.gz"
PREFIX = "max31855-repair-evidence/utility/patched/"


def fixture(archive, name, digest):
    matches = [m for m in archive.getmembers() if m.name == PREFIX + name]
    if len(matches) != 1 or not matches[0].isfile():
        raise ValueError("Expected one regular source fixture: " + name)
    data = archive.extractfile(matches[0]).read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Source fixture changed: " + name)
    return data


STUBS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "iio_utils.h"
const char *iio_dir = "/test-only-no-device/";
static int touched(const char *operation) {
    fprintf(stderr, "CLI_DEVICE_ACCESS %s\n", operation);
    exit(66);
}
int find_type_by_name(const char *n, const char *t) {
    (void)n; (void)t; return touched("find");
}
int read_sysfs_string(const char *n, const char *d, char *s) {
    (void)n; (void)d; (void)s; return touched("read");
}
int read_sysfs_posint(const char *n, const char *d) {
    (void)n; (void)d; return touched("read-int");
}
int build_channel_array(const char *d, int b, struct iio_channel_info **c, int *n) {
    (void)d; (void)b; (void)c; (void)n; return touched("layout");
}
int write_sysfs_int(const char *n, const char *d, int v) {
    (void)n; (void)d; (void)v; return touched("write-int");
}
int write_sysfs_string(const char *n, const char *d, const char *v) {
    (void)n; (void)d; (void)v; return touched("write-string");
}
int write_sysfs_string_and_verify(const char *n, const char *d, const char *v) {
    (void)n; (void)d; (void)v; return touched("write-verify");
}
'''


class Max31855CliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="max31855-cli-")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.directory = Path(cls.temp.name)
        with tarfile.open(ARCHIVE, "r:gz") as archive:
            cls.original = fixture(archive, "iio_generic_buffer.c", build.MAIN).decode()
            header = fixture(archive, "iio_utils.h", build.HEADER)
        cls.source = build.specialize(cls.original)
        (cls.directory / "main.c").write_text(cls.source)
        (cls.directory / "iio_utils.h").write_bytes(header)
        (cls.directory / "fault_display.h").write_bytes(
            (ROOT / "experiments/max31855_fault_display/fault_display.h").read_bytes())
        (cls.directory / "stubs.c").write_text(STUBS)
        (cls.directory / "linux/iio").mkdir(parents=True)
        (cls.directory / "linux/types.h").write_text("/* No Linux-only types used by this main. */\n")
        (cls.directory / "endian.h").write_text("/* Decoder uses explicit byte shifts. */\n")
        (cls.directory / "linux/iio/buffer.h").write_text(
            "#define IIO_BUFFER_GET_FD_IOCTL _IOWR('i', 0x91, int)\n")
        cls.binary = cls.directory / "utility"
        command = [os.environ.get("CC", "cc"), "-std=gnu11", "-D_GNU_SOURCE", "-O2",
                   "-Wall", "-Wextra", "-I" + str(cls.directory),
                   str(cls.directory / "main.c"), str(cls.directory / "stubs.c"),
                   "-o", str(cls.binary)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise AssertionError("Complete generated main did not compile:\n" + result.stderr)

    def run_cli(self, *args):
        return subprocess.run([str(self.binary), *args], capture_output=True,
                              text=True, timeout=3)

    def reject(self, option, value, marker="MAX31855_NUMBER_REJECTED"):
        args = ["-N", "0", "-g", option, value]
        result = self.run_cli(*args)
        self.assertNotEqual(result.returncode, 0, args)
        self.assertNotEqual(result.returncode, 66, args)
        self.assertIn(marker, result.stderr, args)
        self.assertNotIn("CLI_DEVICE_ACCESS", result.stderr, args)
        self.assertNotIn("device number being used", result.stdout, args)

    def test_malformed_tokens_reject_before_device_access(self):
        for option in ("-b", "-c", "-l", "-N", "-T", "-w"):
            for value in ("", "garbage", "0junk", "1.5", "+1", " 1", "1 ", "0x10", "\t2", "1\n"):
                with self.subTest(option=option, value=value):
                    self.reject(option, value)

    def test_unsigned_negative_tokens_reject(self):
        for option in ("-b", "-l", "-N", "-T", "-w"):
            for value in ("-1", "-0", "-4294967296"):
                with self.subTest(option=option, value=value):
                    self.reject(option, value)
        for value in ("-2", "-01", "-1junk", "-9223372036854775808"):
            with self.subTest(count=value):
                self.reject("-c", value)

    def test_destination_overflow_rejects_before_narrowing(self):
        int_max = (1 << (ctypes.sizeof(ctypes.c_int) * 8 - 1)) - 1
        long_max = (1 << (ctypes.sizeof(ctypes.c_longlong) * 8 - 1)) - 1
        ulong_max = (1 << (ctypes.sizeof(ctypes.c_ulong) * 8)) - 1
        for option, maximum in (("-b", int_max), ("-N", int_max), ("-T", int_max),
                                ("-c", long_max), ("-l", ulong_max), ("-w", ulong_max)):
            for value in (str(maximum + 1), "184467440737095516160", "9" * 200):
                with self.subTest(option=option, value=value):
                    self.reject(option, value)
        self.reject("-b", "4294967296")
        self.reject("-N", "4294967296")

    def test_supported_range_controls_reach_device_lookup(self):
        int_max = (1 << (ctypes.sizeof(ctypes.c_int) * 8 - 1)) - 1
        long_max = (1 << (ctypes.sizeof(ctypes.c_longlong) * 8 - 1)) - 1
        ulong_max = (1 << (ctypes.sizeof(ctypes.c_ulong) * 8)) - 1
        cases = [[], ["-b", "0"], ["-c", "-1"], ["-c", "0"], ["-c", "1"],
                 ["-c", str(long_max)], ["-l", "1"], ["-l", "1048576"],
                 ["-N", str(int_max)], ["-N", "0001"], ["-T", str(int_max)],
                 ["-w", "0"], ["-w", str(ulong_max)]]
        for args in cases:
            with self.subTest(arguments=args):
                result = self.run_cli("-N", "0", "-g", *args)
                self.assertEqual(result.returncode, 66, result.stderr)
                self.assertIn("CLI_DEVICE_ACCESS", result.stderr)
                self.assertNotIn("REJECTED", result.stderr)
        self.assertIn("device number being used is " + str(int_max),
                      self.run_cli("-N", str(int_max), "-g").stdout)
        self.assertIn("device number being used is 1", self.run_cli("-N", "0001", "-g").stdout)

    def test_existing_layout_option_limits_still_reject(self):
        for option, value in (("-b", "1"), ("-l", "0"), ("-l", "1048577")):
            with self.subTest(option=option, value=value):
                self.reject(option, value, "MAX31855_OPTIONS_REJECTED")
        for option in ("-a", "-A", "-e"):
            with self.subTest(option=option):
                result = self.run_cli("-N", "0", "-g", option)
                self.assertIn("MAX31855_OPTIONS_REJECTED", result.stderr)
                self.assertNotIn("CLI_DEVICE_ACCESS", result.stderr)

    def test_pinned_source_mutation_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "pinned generic main differs"):
            build.specialize(self.original + "\n")


if __name__ == "__main__":
    unittest.main()
