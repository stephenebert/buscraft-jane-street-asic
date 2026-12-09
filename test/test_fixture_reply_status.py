# SPDX-License-Identifier: Apache-2.0
"""Compile the fixture's real packet guard with its ABI types and errno replies."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class FixtureReplyStatusTests(unittest.TestCase):
    def test_signed_errors_and_unsigned_count_bounds(self):
        compiler = shutil.which('cc')
        if compiler is None:
            self.skipTest('a C compiler is needed for the integer-promotion check')
        source = (ROOT / 'experiments/race_window/kernel_fixture.c').read_text()
        match = re.search(r'if \((!request_ready.+?)\)\n\s+goto invalid;', source, re.S)
        self.assertIsNotNone(match)
        guard = match.group(1)
        header = (ROOT / 'experiments/linux_integration/guest_protocol.h').read_text()
        header = header.replace('#include <linux/types.h>', '''#include <stdint.h>
typedef uint8_t __u8;
typedef uint16_t __u16;
typedef uint32_t __u32;
typedef int32_t __s32;
typedef uint32_t u32;''').replace('#include <linux/ioctl.h>', '')
        cases = '''
int main(void) {
    int errors[] = {-110, -5, -1, 0, 1, 2};
    for (unsigned i = 0; i < sizeof(errors)/sizeof(errors[0]); ++i)
        if (!accept(errors[i], 2)) return 1;
    if (accept(3, 2) || accept(2147483647, 2)) return 2;
    if (!accept(0, 0) || accept(1, 0)) return 3;
    return 0;
}
'''
        def program(condition):
            return header + '''
static int accept(__s32 status, __u32 count) {
    int request_ready = 1, request_taken = 1, reply_ready = 0;
    struct li_packet packet = {.version=LI_VERSION, .id=4, .op=LI_OP_XFER,
                               .status=status, .count=count, .irq=0};
    struct li_packet request_packet = packet;
    return !(''' + condition + ''');
}
''' + cases
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            for name, condition, expected in (
                ('current', guard, 0),
                ('unsigned-regression', guard.replace('packet.status >= 0 && (u32)packet.status', 'packet.status'), 1),
            ):
                with self.subTest(variant=name):
                    cfile = path / (name + '.c')
                    cfile.write_text(program(condition))
                    binary = path / name
                    built = subprocess.run([compiler, '-std=c11', '-Wall', '-Wextra',
                                            str(cfile), '-o', str(binary)], text=True, capture_output=True)
                    self.assertEqual(built.returncode, 0, built.stderr)
                    result = subprocess.run([str(binary)])
                    self.assertEqual(result.returncode, expected)


if __name__ == '__main__':
    unittest.main()
