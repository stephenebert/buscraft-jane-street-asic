"""The guest's lease timestamp must not include serial output latency."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class KernelGuestClockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="guest-clock-")
        cls.addClassCleanup(cls.temporary.cleanup)
        directory = Path(cls.temporary.name)
        guest = (ROOT / "experiments/linux_host_kernel_test/guest.c").read_text()
        helpers = guest[guest.index("static void check("):guest.index("int main(void)")]
        harness = directory / "clock.c"
        harness.write_text('''#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
static int fail_clock;
static int fake_clock_gettime(clockid_t clock, struct timespec *value)
{
    if (clock != CLOCK_MONOTONIC || fail_clock) {
        errno = EIO;
        return -1;
    }
    value->tv_sec = 12;
    value->tv_nsec = 34;
    return 0;
}
#define clock_gettime fake_clock_gettime
''' + helpers + '''
int main(int argc, char **argv)
{
    (void)argv;
    fail_clock = argc > 1;
    return now() == 12000000034ULL ? 0 : 1;
}
''')
        cls.executable = directory / "clock"
        compiler = shutil.which("cc")
        if compiler is None:
            raise RuntimeError("A C compiler is required for the guest clock check")
        subprocess.run([compiler, "-std=c11", str(harness), "-o", str(cls.executable)],
                       check=True, capture_output=True, text=True, timeout=30)

    def test_success_returns_sample_without_console_output(self):
        result = subprocess.run([self.executable], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def test_clock_failure_still_exits_with_error(self):
        result = subprocess.run([self.executable, "fail"], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.startswith("clock:"), result.stderr)


if __name__ == "__main__":
    unittest.main()
