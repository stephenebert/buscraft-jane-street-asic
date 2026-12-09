"""Compile the real reply handler against CPU stubs to check its ABI decisions.

This covers packet acceptance and error propagation, not kernel concurrency,
interrupt handling or a fresh Linux/RTL integration run.
"""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'experiments/linux_integration'


def reply_handler():
    source = (FIXTURE / 'kernel_fixture.c').read_text()
    start = source.index('static ssize_t fixture_write(')
    end = source.index('\nstatic const struct property_entry', start)
    return source[start:end]


def compile_and_run(tmp_path, handler):
    compiler = shutil.which('cc')
    assert compiler, 'A C compiler is required for the fixture ABI regression'
    linux = tmp_path / 'linux'
    linux.mkdir()
    (linux / 'types.h').write_text('''#include <stdint.h>
typedef uint8_t __u8;
typedef uint16_t __u16;
typedef uint32_t __u32;
typedef int32_t __s32;
''')
    (linux / 'ioctl.h').write_text('/* ioctl macros are not used by this handler. */\n')
    source = tmp_path / 'reply.c'
    source.write_text('''#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <sys/types.h>
#include "guest_protocol.h"
typedef uint32_t u32;
typedef int64_t loff_t;
#define __user
struct file { int unused; };
static struct li_packet request_packet, reply_packet;
static bool request_ready, request_taken, reply_ready;
static unsigned int protocol_errors;
static int reply_wait, wakes;
#define spin_lock_irqsave(lock, flags) ((void)(flags = 0))
#define spin_unlock_irqrestore(lock, flags) ((void)flags)
static int copy_from_user(void *dest, const void *src, size_t size) {
    memcpy(dest, src, size); return 0;
}
static void wake_up_interruptible(int *wait) { (void)wait; ++wakes; }
_Static_assert((__s32)-1 < 0, "reply status must be signed");
_Static_assert((__u32)-1 > 0, "message count must be unsigned");
''' + handler + '''
static void exercise(int status, unsigned count, bool accepted, bool wrong_id) {
    struct li_packet incoming = { .version = LI_VERSION, .id = 17,
        .op = LI_OP_XFER, .count = count, .status = status };
    request_packet = incoming;
    incoming.id += wrong_id;
    request_ready = request_taken = true;
    reply_ready = false;
    protocol_errors = wakes = 0;
    memset(&reply_packet, 0x5a, sizeof(reply_packet));
    ssize_t result = fixture_write(NULL, (const char *)&incoming, sizeof(incoming), NULL);
    if (accepted) {
        assert(result == (ssize_t)sizeof(incoming));
        assert(reply_ready && !protocol_errors && wakes == 1);
        assert(reply_packet.status == status);
    } else {
        assert(result == -EPROTO);
        assert(!reply_ready && protocol_errors == 1 && wakes == 0);
        assert(reply_packet.status == 0x5a5a5a5a);
    }
}
int main(void) {
    const int errors[] = {-EIO, -ETIMEDOUT, -121, -4095};
    for (unsigned count = 1; count <= LI_MAX_MSGS; ++count) {
        for (unsigned e = 0; e < sizeof(errors)/sizeof(errors[0]); ++e)
            exercise(errors[e], count, true, false);
        for (int status = 0; status <= (int)count; ++status)
            exercise(status, count, true, false);
        exercise(count + 1, count, false, false);
        exercise(-EIO, count, false, true);
    }
    return 0;
}
''')
    executable = tmp_path / 'reply'
    result = subprocess.run([compiler, '-std=c11', '-Werror=sign-compare',
                             '-I', str(tmp_path), '-I', str(FIXTURE), str(source), '-o', str(executable)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return subprocess.run([str(executable)], capture_output=True, text=True)


def test_reply_handler_accepts_negative_errno_and_rejects_invalid_replies(tmp_path):
    result = compile_and_run(tmp_path, reply_handler())
    assert result.returncode == 0, result.stderr


def test_previous_unsigned_comparison_fails_regression(tmp_path):
    old = reply_handler().replace('packet.status >= 0 &&\n                          (u32)packet.status > packet.count',
                                 '(u32)packet.status > packet.count')
    assert old != reply_handler()
    # The cast preserves the old expression's implicit conversion while allowing
    # the mutation to compile under the warning gate, so the runtime must catch it.
    result = compile_and_run(tmp_path, old)
    assert result.returncode != 0
