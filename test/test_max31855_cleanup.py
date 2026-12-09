"""Compile the actual generated utility against stateful IIO adapters.

The fake device state survives process exit. Tests inspect it before restarting
the utility, with no fixture cleanup. No kernel or physical device is used.
"""
import errno
import os
from pathlib import Path
import signal
import subprocess
import tarfile
import tempfile
import unittest

from experiments.max31855_fault_display import build
from test_max31855_cli_validation import ARCHIVE, ROOT, fixture


WRAPPER = r'''
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/ioctl.h>
#include <fcntl.h>
#include <unistd.h>
#include <poll.h>
int probe_open(const char *, int, ...);
int probe_stat(const char *, struct stat *);
ssize_t probe_read(int, void *, size_t);
int probe_ioctl(int, unsigned long, ...);
int probe_close(int);
int probe_poll(struct pollfd *, nfds_t, int);
#define open probe_open
#define stat(...) probe_stat(__VA_ARGS__)
#define read probe_read
#define ioctl probe_ioctl
#define close probe_close
#define poll probe_poll
#include "generated-main.c"
'''

STUBS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <errno.h>
#include <signal.h>
#include <sys/stat.h>
#include <unistd.h>
#include <poll.h>
#include "iio_utils.h"
const char *iio_dir = "/simulated-iio-only/";
static int loaded, enabled, attached;
static const char *scenario;

static void load(void) {
    if (loaded) return;
    loaded = 1;
    scenario = getenv("SCENARIO");
    FILE *f = fopen(getenv("STATE_FILE"), "r");
    if (!f || fscanf(f, "%d %d", &enabled, &attached) != 2) exit(90);
    fclose(f);
}
static int is(const char *value) { load(); return !strcmp(scenario, value); }
static void save(void) {
    FILE *f = fopen(getenv("STATE_FILE"), "w");
    if (!f) exit(91);
    fprintf(f, "%d %d\n", enabled, attached);
    if (fclose(f)) exit(92);
}
int find_type_by_name(const char *name, const char *type) {
    (void)name; (void)type; load(); return 0;
}
int read_sysfs_string(const char *name, const char *directory, char *value) {
    (void)directory; load();
    if (!strcmp(name, "name")) { strcpy(value, "maxim_thermocouple"); return 0; }
    if (strcmp(name, "trigger/current_trigger")) exit(93);
    if (is("trigger-read-fail")) return -EIO;
    if (is("signal-before-trigger")) raise(SIGTERM);
    if (attached) { strcpy(value, "existing-trigger"); return 0; }
    *value = 0;
    return -ENODATA;
}
int read_sysfs_posint(const char *name, const char *directory) {
    (void)directory; load();
    if (strcmp(name, "enable")) exit(94);
    if (is("buffer-read-fail")) return -EIO;
    return enabled;
}
int build_channel_array(const char *directory, int index,
                        struct iio_channel_info **channels, int *count) {
    (void)directory; (void)index; load();
    *count = 2; *channels = calloc(2, sizeof(**channels));
    if (!*channels) exit(95);
    for (int i = 0; i < 2; i++) {
        struct iio_channel_info *p = &(*channels)[i];
        p->name = strdup(i ? "in_temp_ambient" : "in_temp");
        p->generic_name = strdup("in_temp"); p->index = i; p->bytes = 2;
        p->bits_used = i ? 12 : 14; p->shift = i ? 4 : 2;
        p->mask = i ? 4095 : 16383; p->be = 1; p->is_signed = 1;
        p->scale = i ? 62.5f : 250.f;
    }
    return 0;
}
int write_sysfs_int(const char *name, const char *directory, int value) {
    (void)directory; load();
    fprintf(stderr, "WRITE_INT %s=%d\n", name, value);
    if (!strcmp(name, "length")) return is("length-fail") ? -EIO : 0;
    if (strcmp(name, "enable")) exit(96);
    if (!value && (is("disable-fail") || is("read-and-disable-fail"))) return -EBUSY;
    enabled = value; save();
    if (value && is("enable-mutated-fail")) return -EIO;
    if (value && is("signal-enable")) raise(SIGTERM);
    return 0;
}
int write_sysfs_string(const char *name, const char *directory, const char *value) {
    (void)directory; load();
    fprintf(stderr, "WRITE_STRING %s=%s\n", name, value);
    if (strcmp(name, "trigger/current_trigger") || strcmp(value, "NULL")) exit(97);
    if (enabled || is("detach-fail")) return -EBUSY;
    attached = 0; save(); return 0;
}
int write_sysfs_string_and_verify(const char *name, const char *directory, const char *value) {
    (void)directory; load();
    fprintf(stderr, "WRITE_VERIFY %s=%s\n", name, value);
    if (enabled || attached) return -EBUSY;
    if (is("trigger-write-fail")) return -EIO;
    attached = 1; save();
    return is("trigger-mutated-fail") ? -EIO : 0;
}
int probe_open(const char *path, int flags, ...) {
    (void)path; (void)flags;
    if (is("open-fail")) { errno = EIO; return -1; }
    return 100;
}
int probe_stat(const char *path, struct stat *state) {
    (void)path; memset(state, 0, sizeof(*state)); state->st_mode = S_IFDIR; return 0;
}
ssize_t probe_read(int fd, void *data, size_t length) {
    (void)length;
    if (fd == 100) { errno = EBUSY; return -1; }
    if (is("read-fail") || is("read-and-disable-fail")) { errno = EIO; return -1; }
    const unsigned char frame[] = { 0x01, 0x94, 0x14, 0x00 };
    memcpy(data, frame, sizeof(frame)); return sizeof(frame);
}
int probe_ioctl(int fd, unsigned long command, ...) {
    (void)fd; (void)command;
    va_list args; va_start(args, command); int *value = va_arg(args, int *);
    *value = 101; va_end(args); return 0;
}
int probe_close(int fd) { (void)fd; return 0; }
int probe_poll(struct pollfd *fds, nfds_t count, int timeout) {
    static int calls;
    (void)fds; (void)count;
    if (timeout != 100) exit(98);
    ++calls;
    if (is("signal-poll")) { raise(SIGTERM); errno = EINTR; return -1; }
    if (is("signal-before-poll")) { raise(SIGTERM); return 0; }
    if (is("poll-timeout") && calls == 1) return 0;
    return 1;
}
'''


class Max31855CleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="max31855-cleanup-")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.directory = Path(cls.temp.name)
        with tarfile.open(ARCHIVE) as archive:
            original = fixture(archive, "iio_generic_buffer.c", build.MAIN).decode()
            header = fixture(archive, "iio_utils.h", build.HEADER)
        (cls.directory / "generated-main.c").write_text(build.specialize(original))
        (cls.directory / "iio_utils.h").write_bytes(header)
        (cls.directory / "fault_display.h").write_bytes(
            (ROOT / "experiments/max31855_fault_display/fault_display.h").read_bytes())
        (cls.directory / "wrapped-main.c").write_text(WRAPPER)
        (cls.directory / "stubs.c").write_text(STUBS)
        (cls.directory / "linux/iio").mkdir(parents=True)
        (cls.directory / "linux/types.h").write_text("/* No Linux-only types used. */\n")
        (cls.directory / "endian.h").write_text("/* Decoder uses explicit byte shifts. */\n")
        (cls.directory / "linux/iio/buffer.h").write_text(
            "#define IIO_BUFFER_GET_FD_IOCTL _IOWR('i', 0x91, int)\n")
        cls.binary = cls.directory / "utility"
        command = [os.environ.get("CC", "cc"), "-std=gnu11", "-D_GNU_SOURCE", "-O2",
                   "-Wall", "-Wextra", "-I" + str(cls.directory),
                   str(cls.directory / "wrapped-main.c"), str(cls.directory / "stubs.c"),
                   "-o", str(cls.binary)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise AssertionError("Generated utility did not compile:\n" + result.stderr)

    def setUp(self):
        self.state = self.directory / "device-state"
        self.state.write_text("0 0\n")

    def capture(self, scenario="normal", count=1, triggerless=False):
        args = [str(self.binary), "-N", "0", "-c", str(count)]
        args += ["-g"] if triggerless else ["-t", "sysfstrig0"]
        result = subprocess.run(args, env=dict(os.environ, SCENARIO=scenario,
                                STATE_FILE=str(self.state)), capture_output=True, text=True, timeout=3)
        return result, tuple(map(int, self.state.read_text().split()))

    def assert_clean(self, state):
        self.assertEqual(state, (0, 0), "utility left buffer or trigger active")

    def assert_restart(self):
        result, state = self.capture()
        self.assertEqual(result.returncode, 1, result.stderr)  # Pinned utility poll return convention.
        self.assertIn("thermocouple_mC=25250.0000", result.stdout)
        self.assert_clean(state)

    def test_capture_cleanup_and_immediate_restart(self):
        for _ in range(3):
            result, state = self.capture()
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assert_clean(state)
            self.assertLess(result.stderr.index("WRITE_INT enable=0"),
                            result.stderr.index("WRITE_STRING trigger/current_trigger=NULL"))

    def test_no_samples_still_releases_owned_trigger(self):
        result, state = self.capture(count=0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_clean(state)
        self.assert_restart()

    def test_setup_and_read_failures_clean_up_before_restart(self):
        for scenario in ("trigger-write-fail", "trigger-mutated-fail", "open-fail",
                         "length-fail", "enable-mutated-fail", "read-fail"):
            with self.subTest(scenario=scenario):
                result, state = self.capture(scenario)
                self.assertEqual(result.returncode, (-errno.EIO) % 256, result.stderr)
                self.assert_clean(state)
                self.assert_restart()

    def test_interruptions_clean_up_in_main_before_restart(self):
        for scenario in ("signal-before-trigger", "signal-enable", "signal-poll", "signal-before-poll"):
            with self.subTest(scenario=scenario):
                result, state = self.capture(scenario)
                self.assertEqual(result.returncode, (-signal.SIGTERM) % 256, result.stderr)
                self.assertIn("Caught signal", result.stderr)
                self.assert_clean(state)
                if scenario == "signal-before-trigger":
                    self.assertNotIn("WRITE_", result.stderr)
                self.assert_restart()

    def test_poll_timeout_does_not_consume_requested_capture(self):
        result, state = self.capture("poll-timeout")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.count("thermocouple_mC="), 1)
        self.assert_clean(state)

    def test_preexisting_capture_or_trigger_is_not_modified(self):
        for initial in ((1, 1), (0, 1)):
            with self.subTest(initial=initial):
                self.state.write_text("%d %d\n" % initial)
                result, state = self.capture()
                self.assertEqual(result.returncode, (-errno.EBUSY) % 256, result.stderr)
                self.assertEqual(state, initial)
                self.assertNotIn("WRITE_", result.stderr)

    def test_unreadable_state_is_rejected_without_mutation(self):
        for scenario in ("buffer-read-fail", "trigger-read-fail"):
            with self.subTest(scenario=scenario):
                result, state = self.capture(scenario)
                self.assertEqual(result.returncode, (-errno.EIO) % 256, result.stderr)
                self.assert_clean(state)
                self.assertNotIn("WRITE_", result.stderr)

    def test_triggerless_mode_leaves_binding_untouched(self):
        for attached in (0, 1):
            with self.subTest(attached=attached):
                self.state.write_text("0 %d\n" % attached)
                result, state = self.capture(triggerless=True)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(state, (0, attached))
                self.assertNotIn("WRITE_STRING", result.stderr)
                self.assertNotIn("WRITE_VERIFY", result.stderr)

    def test_cleanup_failure_is_reported_and_not_a_success(self):
        for scenario, remaining in (("disable-fail", (1, 1)), ("detach-fail", (0, 1))):
            with self.subTest(scenario=scenario):
                self.state.write_text("0 0\n")
                result, state = self.capture(scenario)
                self.assertEqual(result.returncode, (-errno.EBUSY) % 256, result.stderr)
                self.assertEqual(state, remaining)
                self.assertIn("Failed to disable", result.stderr)
                self.assertIn("WRITE_STRING trigger/current_trigger=NULL", result.stderr)
                # A second process must reject the unresolved state, not mask it.
                again, state = self.capture()
                self.assertEqual(again.returncode, (-errno.EBUSY) % 256, again.stderr)
                self.assertEqual(state, remaining)
                self.assertNotIn("WRITE_", again.stderr)

    def test_cleanup_error_does_not_replace_capture_error(self):
        result, state = self.capture("read-and-disable-fail")
        self.assertEqual(result.returncode, (-errno.EIO) % 256, result.stderr)
        self.assertEqual(state, (1, 1))
        self.assertIn("Failed to disable buffer", result.stderr)
        self.assertIn("Failed to disable trigger", result.stderr)


if __name__ == "__main__":
    unittest.main()
