/* SPDX-License-Identifier: GPL-2.0-only */
/* Exercise real sysfs reads, raw IIO scans, and the unchanged kernel utility.
 * This program deliberately has no sensor model or expected reply constant.
 */
#define _GNU_SOURCE
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include <linux/iio/buffer.h>
#include "guest_protocol.h"

static int fixture = -1;
static pid_t broker_pid;
static char device_dir[128], scan_dir[160], trigger_now[160];

static void die(const char *what)
{
    fprintf(stderr, "MX_ERROR %s errno=%d %s\n", what, errno, strerror(errno));
    if (broker_pid > 0)
        kill(broker_pid, SIGTERM);
    exit(2);
}

static long long now_ms(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) die("monotonic clock");
    return ts.tv_sec * 1000LL + ts.tv_nsec / 1000000;
}

static void write_all(int fd, const void *data, size_t count)
{
    const char *p = data;
    while (count) {
        ssize_t n = write(fd, p, count);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) die("write");
        p += n;
        count -= n;
    }
}

static int open_retry(const char *path, int flags)
{
    for (int i = 0; i < 100; ++i) {
        int fd = open(path, flags);
        if (fd >= 0) return fd;
        usleep(100000);
    }
    die(path);
    return -1;
}

static ssize_t read_text(const char *path, char *text, size_t capacity)
{
    int fd = open(path, O_RDONLY);
    ssize_t n;
    if (fd < 0) return -1;
    do n = read(fd, text, capacity - 1); while (n < 0 && errno == EINTR);
    int saved_errno = errno;
    close(fd);
    errno = saved_errno;
    if (n >= 0) {
        text[n] = 0;
        while (n && isspace((unsigned char)text[n - 1])) text[--n] = 0;
    }
    return n;
}

static void set_file(const char *path, const char *value)
{
    int fd = open(path, O_WRONLY);
    if (fd < 0) die(path);
    write_all(fd, value, strlen(value));
    if (close(fd)) die("close sysfs write");
}

static void device_set(const char *suffix, const char *value)
{
    char path[256];
    snprintf(path, sizeof(path), "%s/%s", device_dir, suffix);
    set_file(path, value);
}

static void scan_set(const char *suffix, const char *value)
{
    char path[256];
    snprintf(path, sizeof(path), "%s/%s", scan_dir, suffix);
    set_file(path, value);
}

static struct mx_state fixture_state(void)
{
    struct mx_state state;
    if (ioctl(fixture, MX_IOC_STATE, &state)) die("fixture state");
    return state;
}

static void broker(void)
{
    struct mx_packet packet;
    int wire, fd;
    close(fixture);
    broker_pid = 0;
    fd = open_retry("/dev/mx_fixture", O_RDWR);
    wire = open_retry("/dev/vport0p1", O_RDWR);
    for (;;) {
        char request[80], response[160], hex[16], trailing;
        unsigned int id;
        int status, consumed = 0;
        size_t used = 0;
        ssize_t n;
        do n = read(fd, &packet, sizeof(packet)); while (n < 0 && errno == EINTR);
        if (n != sizeof(packet) || packet.version != MX_VERSION || packet.length != MX_BYTES) {
            errno = EPROTO; die("request ABI");
        }
        snprintf(request, sizeof(request), "SPI %u %u\n", packet.id, packet.length);
        printf("MX_REQUEST %s", request);
        write_all(wire, request, strlen(request));
        while (used < sizeof(response) - 1) {
            do n = read(wire, response + used, 1); while (n < 0 && errno == EINTR);
            if (n != 1) { errno = EPIPE; die("transport EOF"); }
            if (response[used++] == '\n') break;
        }
        if (!used || response[used - 1] != '\n') { errno = EMSGSIZE; die("transport line"); }
        response[used] = 0;
        printf("MX_RESPONSE %s", response);
        if (sscanf(response, "DATA %u %d %15s%n", &id, &status, hex, &consumed) != 3 ||
            id != packet.id || status > 0 || status < -4095 || strlen(hex) != 8 ||
            sscanf(response + consumed, " %c", &trailing) == 1) {
            errno = EPROTO; die("transport fields");
        }
        for (unsigned int i = 0; i < MX_BYTES; ++i) {
            unsigned int value;
            if (!isxdigit((unsigned char)hex[2*i]) || !isxdigit((unsigned char)hex[2*i+1]) ||
                sscanf(hex + 2*i, "%2x", &value) != 1) {
                errno = EPROTO; die("transport hex");
            }
            packet.data[i] = value;
        }
        packet.status = status;
        do n = write(fd, &packet, sizeof(packet)); while (n < 0 && errno == EINTR);
        if (n != sizeof(packet)) die("response ABI");
    }
}

static int discover_device(void)
{
    char path[256], text[128];
    for (int attempt = 0; attempt < 100; ++attempt) {
        for (int i = 0; i < 32; ++i) {
            snprintf(path, sizeof(path), "/sys/bus/iio/devices/iio:device%d/name", i);
            if (read_text(path, text, sizeof(text)) > 0 && !strcmp(text, "maxim_thermocouple")) {
                snprintf(device_dir, sizeof(device_dir), "/sys/bus/iio/devices/iio:device%d", i);
                snprintf(scan_dir, sizeof(scan_dir), "%s/buffer0", device_dir);
                printf("MX_DEVICE index=%d name=%s\n", i, text);
                return i;
            }
        }
        usleep(100000);
    }
    errno = ENODEV; die("IIO thermocouple not found"); return -1;
}

static void metadata(void)
{
    const char *paths[] = {
        "in_temp_scale", "in_temp_ambient_scale", "in_temp_thermocouple_type",
        "buffer0/in_temp_type", "buffer0/in_temp_index",
        "buffer0/in_temp_ambient_type", "buffer0/in_temp_ambient_index",
        "buffer0/in_timestamp_type", "buffer0/in_timestamp_index",
    };
    for (unsigned int i = 0; i < sizeof(paths) / sizeof(paths[0]); ++i) {
        char path[256], text[128];
        snprintf(path, sizeof(path), "%s/%s", device_dir, paths[i]);
        if (read_text(path, text, sizeof(text)) < 0) die(path);
        printf("MX_META %s=%s\n", paths[i], text);
    }
}

static void direct_read(const char *channel)
{
    char path[256], text[128];
    snprintf(path, sizeof(path), "%s/in_%s_raw", device_dir, channel);
    errno = 0;
    if (read_text(path, text, sizeof(text)) < 0)
        printf("MX_DIRECT channel=%s errno=%d\n", channel, errno);
    else
        printf("MX_DIRECT channel=%s errno=0 value=%s\n", channel, text);
}

static void make_trigger(void)
{
    char path[256], text[128];
    set_file("/sys/bus/iio/devices/iio_sysfs_trigger/add_trigger", "0\n");
    for (int i = 0; i < 32; ++i) {
        snprintf(path, sizeof(path), "/sys/bus/iio/devices/trigger%d/name", i);
        if (read_text(path, text, sizeof(text)) > 0 && !strcmp(text, "sysfstrig0")) {
            snprintf(trigger_now, sizeof(trigger_now), "/sys/bus/iio/devices/trigger%d/trigger_now", i);
            printf("MX_TRIGGER index=%d name=%s\n", i, text);
            return;
        }
    }
    errno = ENODEV; die("sysfs trigger not found");
}

static void trigger_once(void)
{
    struct mx_state before = fixture_state(), after;
    long long deadline = now_ms() + 125000;
    set_file(trigger_now, "1\n");
    for (;;) {
        after = fixture_state();
        if (after.completed == before.completed + 1 && !after.busy) break;
        if (after.completed > before.completed + 1 || now_ms() > deadline) {
            errno = ETIMEDOUT; die("one triggered SPI transfer");
        }
        usleep(1000);
    }
    if (after.last_status || after.protocol_errors) { errno = EIO; die("trigger transport"); }
    /* Let the driver's threaded handler finish notify_done before retriggering.
     * This guest delay is not a statement about physical chip timing. */
    usleep(20000);
}

static void raw_scans(int device)
{
    char path[64];
    unsigned char data[4];
    int fd, buffer_fd = 0;
    snprintf(path, sizeof(path), "/dev/iio:device%d", device);
    fd = open_retry(path, O_RDONLY | O_NONBLOCK);
    if (ioctl(fd, IIO_BUFFER_GET_FD_IOCTL, &buffer_fd)) die("raw buffer fd");
    close(fd);
    device_set("trigger/current_trigger", "sysfstrig0\n");
    device_set("buffer0/length", "1\n");
    device_set("buffer0/watermark", "1\n");
    device_set("buffer0/enable", "1\n");
    for (int i = 0; i < 3; ++i) {
        struct pollfd pollfd = { .fd = buffer_fd, .events = POLLIN };
        trigger_once();
        if (poll(&pollfd, 1, 10000) != 1 || !(pollfd.revents & POLLIN)) {
            errno = ETIMEDOUT; die("raw sample poll");
        }
        ssize_t n = read(buffer_fd, data, sizeof(data));
        if (n != sizeof(data)) { errno = EPROTO; die("raw sample size"); }
        printf("MX_RAW index=%d bytes=%02x%02x%02x%02x\n", i,
               data[0], data[1], data[2], data[3]);
    }
    device_set("buffer0/enable", "0\n");
    device_set("trigger/current_trigger", "NULL\n");
    close(buffer_fd);
}

static int generic_output(int status)
{
    char data[512];
    int fd, result = 0;
    ssize_t n;
    printf("MX_GENERIC_BEGIN\n");
    fd = open("/tmp/generic-output.txt", O_RDONLY);
    if (fd < 0) {
        printf("MX_GENERIC_OUTPUT_UNAVAILABLE errno=%d\n", errno);
        result = -1;
    } else {
        for (;;) {
            n = read(fd, data, sizeof(data));
            if (n < 0 && errno == EINTR) continue;
            if (n <= 0) break;
            write_all(STDOUT_FILENO, data, n);
        }
        if (n < 0) {
            printf("MX_GENERIC_OUTPUT_ERROR errno=%d\n", errno);
            result = -1;
        }
        close(fd);
    }
    printf("MX_GENERIC_END exit=%d signal=%d\n",
           WIFEXITED(status) ? WEXITSTATUS(status) : -1,
           WIFSIGNALED(status) ? WTERMSIG(status) : 0);
    return result;
}

static void generic_scans(int device)
{
    char number[32], enable_path[256], text[64];
    pid_t child;
    int status;
    long long deadline;
    snprintf(number, sizeof(number), "%d", device);
    printf("MX_GENERIC_START\n");
    child = fork();
    if (child < 0) die("generic fork");
    if (!child) {
        int fd = open("/tmp/generic-output.txt", O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (fd < 0 || dup2(fd, STDOUT_FILENO) < 0 || dup2(fd, STDERR_FILENO) < 0)
            _exit(126);
        close(fd);
        close(fixture);
        execl("/iio_generic_buffer", "iio_generic_buffer", "-N", number,
              "-t", "sysfstrig0", "-l", "1", "-c", "3", (char *)NULL);
        _exit(127);
    }
    printf("MX_GENERIC_PID %d\n", (int)child);
    snprintf(enable_path, sizeof(enable_path), "%s/buffer0/enable", device_dir);
    deadline = now_ms() + 10000;
    printf("MX_GENERIC_WAIT_ENABLE deadline_ms=%lld\n", deadline);
    while (read_text(enable_path, text, sizeof(text)) < 0 || strcmp(text, "1")) {
        pid_t waited = waitpid(child, &status, WNOHANG);
        if (waited == child) {
            generic_output(status);
            errno = ECHILD; die("generic buffer exited before enabling");
        }
        if (waited < 0) die("wait for generic startup");
        if (now_ms() > deadline) {
            kill(child, SIGKILL);
            waitpid(child, &status, 0);
            generic_output(status);
            errno = ETIMEDOUT; die("generic buffer did not enable");
        }
        usleep(1000);
    }
    printf("MX_GENERIC_ENABLED\n");
    /* The enable read only observes buffer-list membership. In this pinned
     * kernel that becomes visible before the trigger handler is attached.
     * A same-value enable write takes mlock, waits for the application's
     * original write to finish, and then returns without reconfiguration. */
    {
        pid_t waited = waitpid(child, &status, WNOHANG);
        if (waited == child) {
            generic_output(status);
            errno = ECHILD; die("generic exited before enable barrier");
        }
        if (waited < 0) die("wait before enable barrier");
    }
    device_set("buffer0/enable", "1\n");
    if (read_text(enable_path, text, sizeof(text)) < 0 || strcmp(text, "1")) {
        errno = EPROTO; die("generic buffer lost enable state");
    }
    printf("MX_GENERIC_ENABLE_BARRIER\n");
    for (int i = 0; i < 3; ++i) trigger_once();
    deadline = now_ms() + 10000;
    for (;;) {
        pid_t waited = waitpid(child, &status, WNOHANG);
        if (waited == child) break;
        if (waited < 0) die("wait for generic completion");
        if (now_ms() > deadline) {
            kill(child, SIGKILL);
            waitpid(child, &status, 0);
            generic_output(status);
            errno = ETIMEDOUT; die("generic buffer did not finish");
        }
        usleep(1000);
    }
    if (generic_output(status)) die("generic output unavailable");
    /* This pinned utility returns the final poll count (1) after a normal
     * event-driven run. The external audit also checks all output lines. */
    if (!WIFEXITED(status) || WEXITSTATUS(status) != 1) {
        errno = ECHILD; die("unexpected generic buffer status");
    }
    if (read_text(enable_path, text, sizeof(text)) < 0 || strcmp(text, "0")) {
        errno = EBUSY; die("generic buffer cleanup did not disable buffer");
    }
    printf("MX_GENERIC_CLEANUP buffer_enabled=%s\n", text);
    /* The pinned utility leaves the trigger selected after normal cleanup.
     * Detach only after observing its own buffer disable. */
    device_set("trigger/current_trigger", "NULL\n");
}

int main(void)
{
    int device, status;
    struct mx_state state;
    setvbuf(stdout, NULL, _IOLBF, 0);
    alarm(240);
    fixture = open_retry("/dev/mx_fixture", O_RDWR);
    broker_pid = fork();
    if (broker_pid < 0) die("broker fork");
    if (!broker_pid) broker();
    if (ioctl(fixture, MX_IOC_PROBE)) die("unchanged MAX31855 driver probe");
    device = discover_device();
    metadata();
    printf("MX_PHASE direct\n");
    direct_read("temp");
    direct_read("temp_ambient");
    make_trigger();
    scan_set("in_temp_en", "1\n");
    scan_set("in_temp_ambient_en", "1\n");
    scan_set("in_timestamp_en", "0\n");
    {
        const char *channels[] = {"in_temp_en", "in_temp_ambient_en", "in_timestamp_en"};
        for (unsigned int i = 0; i < 3; ++i) {
            char path[256], text[64];
            snprintf(path, sizeof(path), "%s/%s", scan_dir, channels[i]);
            if (read_text(path, text, sizeof(text)) < 0) die(path);
            printf("MX_META buffer0/%s=%s\n", channels[i], text);
        }
    }
    printf("MX_PHASE raw\n");
    raw_scans(device);
    printf("MX_PHASE generic\n");
    generic_scans(device);
    state = fixture_state();
    printf("MX_STATE started=%u completed=%u errors=%u busy=%u last_status=%d\n",
           state.started, state.completed, state.protocol_errors, state.busy, state.last_status);
    if (state.started != 8 || state.completed != 8 || state.protocol_errors || state.busy || state.last_status) {
        errno = EPROTO; die("final transfer accounting");
    }
    kill(broker_pid, SIGTERM);
    waitpid(broker_pid, &status, 0);
    broker_pid = 0;
    close(fixture);
    printf("MX_COMPLETE\n");
    return 0;
}
