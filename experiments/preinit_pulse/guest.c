// SPDX-License-Identifier: GPL-2.0-only
/* Race-window copy of experiments/linux_integration/guest.c.
 * Adds bounded, explicitly simulated clock queries after first IRQ completion.
 * Real gpiolib event consumer and separate userspace transport broker.
 * This file contains no driver-version selector or expected event count.
 * Host data crosses a real kernel I2C adapter; GPIO observations use ioctls.
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <stdarg.h>
#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <fcntl.h>
#include <unistd.h>
#include <signal.h>
#include <poll.h>
#include <time.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <sys/reboot.h>
#include <linux/gpio.h>
#include <linux/i2c.h>
#include "../linux_integration/guest_protocol.h"

static const char *conditions[] = { "none", "before", "late" };
static void die(const char *message)
{
    fprintf(stderr, "LI_ERROR %s: %s\n", message, strerror(errno));
    exit(2);
}
static long long now_ms(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) die("clock_gettime");
    return (long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}
static void write_all(int fd, const void *data, size_t length)
{
    const char *p = data;
    while (length) {
        ssize_t n = write(fd, p, length);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) die("write");
        p += n; length -= n;
    }
}
static void format(char *text, size_t capacity, size_t *offset,
                   const char *fmt, ...)
{
    va_list ap;
    int n;
    va_start(ap, fmt);
    n = vsnprintf(text + *offset, capacity - *offset, fmt, ap);
    va_end(ap);
    if (n < 0 || (size_t)n >= capacity - *offset) {
        errno = EMSGSIZE; die("JSON output size");
    }
    *offset += n;
}

/* Small strict JSON tokenizer: no external guest library dependency. */
struct token { int kind, start, end, next, children; };
struct parser { const char *s; size_t at; struct token t[768]; int count; };
static void whitespace(struct parser *p)
{
    while (p->s[p->at] && strchr(" \r\n\t", p->s[p->at])) ++p->at;
}
static int value(struct parser *p, int depth)
{
    int index, end;
    char c;
    if (depth > 12 || p->count >= 768) return -1;
    whitespace(p);
    index = p->count++;
    p->t[index].start = p->at;
    c = p->s[p->at++];
    p->t[index].kind = c;
    p->t[index].children = 0;
    if (c == '{' || c == '[') {
        char closing = c == '{' ? '}' : ']';
        whitespace(p);
        if (p->s[p->at] == closing) ++p->at;
        else for (;;) {
            if (c == '{') {
                whitespace(p);
                if (p->s[p->at] != '"' || value(p, depth + 1) < 0) return -1;
                ++p->t[index].children;
                whitespace(p);
                if (p->s[p->at++] != ':') return -1;
            }
            if (value(p, depth + 1) < 0) return -1;
            ++p->t[index].children;
            whitespace(p);
            if (p->s[p->at] == closing) { ++p->at; break; }
            if (p->s[p->at++] != ',') return -1;
        }
    } else if (c == '"') {
        while (p->s[p->at] && p->s[p->at] != '"') {
            if ((unsigned char)p->s[p->at] < 32) return -1;
            if (p->s[p->at] == '\\') {
                ++p->at;
                if (!p->s[p->at]) return -1;
            }
            ++p->at;
        }
        if (p->s[p->at++] != '"') return -1;
    } else if (c == '-' || isdigit((unsigned char)c)) {
        if (c == '-' && !isdigit((unsigned char)p->s[p->at])) return -1;
        while (isdigit((unsigned char)p->s[p->at])) ++p->at;
        p->t[index].kind = 'n';
    } else if (c == 't' && !strncmp(p->s + p->at, "rue", 3)) {
        p->at += 3; p->t[index].kind = 't';
    } else if (c == 'f' && !strncmp(p->s + p->at, "alse", 4)) {
        p->at += 4; p->t[index].kind = 'f';
    } else if (c == 'n' && !strncmp(p->s + p->at, "ull", 3)) {
        p->at += 3; p->t[index].kind = '0';
    } else return -1;
    end = p->at;
    p->t[index].end = end;
    p->t[index].next = p->count;
    return index;
}
static int member(struct parser *p, const char *name)
{
    int i, found = -1;
    if (p->t[0].kind != '{') return -1;
    for (i = 1; i < p->t[0].next;) {
        int val = p->t[i].next;
        if (p->t[i].kind != '"' || val >= p->count) return -1;
        if ((int)strlen(name) == p->t[i].end - p->t[i].start - 2 &&
            !strncmp(p->s + p->t[i].start + 1, name, strlen(name))) {
            if (found >= 0) return -1;
            found = val;
        }
        i = p->t[val].next;
    }
    return found;
}
static long integer(struct parser *p, int index, long low, long high)
{
    char number[40], *end;
    long n;
    int size;
    if (index < 0 || index >= p->count) goto invalid;
    if (p->t[index].kind == 't') return 1;
    if (p->t[index].kind == 'f') return 0;
    if (p->t[index].kind != 'n') goto invalid;
    size = p->t[index].end - p->t[index].start;
    if (size <= 0 || size >= (int)sizeof(number)) goto invalid;
    memcpy(number, p->s + p->t[index].start, size); number[size] = 0;
    errno = 0;
    n = strtol(number, &end, 10);
    if (errno || *end || n < low || n > high) goto invalid;
    return n;
invalid:
    errno = EPROTO; die("invalid JSON integer"); return 0;
}
static void decode_reply(const char *line, struct li_packet *packet)
{
    struct parser p = { .s = line };
    int data, msg, i, j;
    if (value(&p, 0) != 0) { errno = EPROTO; die("invalid response JSON"); }
    whitespace(&p);
    if (line[p.at]) { errno = EPROTO; die("trailing response content"); }
    if ((unsigned int)integer(&p, member(&p, "id"), 0, UINT_MAX) != packet->id) {
        errno = EPROTO; die("mismatched response id");
    }
    packet->status = integer(&p, member(&p, "status"), -4095, LI_MAX_MSGS);
    packet->irq = integer(&p, member(&p, "irq"), 0, 1);
    if (packet->op != LI_OP_XFER || packet->status < 0) return;
    data = member(&p, "data");
    if (data < 0 || p.t[data].kind != '[' ||
        p.t[data].children != (int)packet->count) goto malformed;
    msg = data + 1;
    for (i = 0; i < (int)packet->count; ++i) {
        int expected = packet->msgs[i].flags & I2C_M_RD ? packet->msgs[i].len : 0;
        if (p.t[msg].kind != '[' || p.t[msg].children != expected) goto malformed;
        j = msg + 1;
        for (int k = 0; k < expected; ++k) {
            packet->msgs[i].data[k] = integer(&p, j, 0, 255);
            j = p.t[j].next;
        }
        msg = p.t[msg].next;
    }
    return;
malformed:
    errno = EPROTO; die("response data shape");
}

static void encode_request(const struct li_packet *p, char *text, size_t capacity)
{
    size_t n = 0;
    unsigned int i, j;
    format(text, capacity, &n, "{\"id\":%u,\"op\":", p->id);
    if (p->op == LI_OP_XFER) {
        format(text, capacity, &n, "\"xfer\",\"msgs\":[");
        for (i = 0; i < p->count; ++i) {
            const struct li_msg *m = &p->msgs[i];
            format(text, capacity, &n, "%s{\"addr\":%u,\"flags\":%u,", i ? "," : "", m->addr, m->flags);
            if (m->flags & I2C_M_RD) format(text, capacity, &n, "\"len\":%u}", m->len);
            else {
                format(text, capacity, &n, "\"data\":[");
                for (j = 0; j < m->len; ++j)
                    format(text, capacity, &n, "%s%u", j ? "," : "", m->data[j]);
                format(text, capacity, &n, "]}");
            }
        }
        format(text, capacity, &n, "]}");
    } else if (p->op == LI_OP_ARM) {
        if (p->condition > 2) { errno = EPROTO; die("condition"); }
        format(text, capacity, &n, "\"arm\",\"condition\":\"%s\"}", conditions[p->condition]);
    } else if (p->op == LI_OP_IRQ) {
        format(text, capacity, &n, "\"irq\"}");
    } else if (p->op == LI_OP_FINISH) {
        const struct li_summary *s = &p->summary;
        if (s->condition > 2) { errno = EPROTO; die("summary condition"); }
        format(text, capacity, &n,
            "\"finish\",\"summary\":{\"condition\":\"%s\",\"notifications\":%u,"
            "\"event_ids\":%u,\"probe_ok\":%u,\"post_read_done\":%u,"
            "\"parent_irqs\":%u,\"shared_services\":%u,\"irq_level\":%u,"
            "\"fixture_xfers\":%u,\"masked\":%u,\"protocol_errors\":%u}}",
            conditions[s->condition], s->notifications, s->event_ids, s->probe_ok,
            s->post_read_done, s->parent_irqs, s->shared_services, s->irq_level,
            s->fixture_xfers, s->masked, s->protocol_errors);
    } else { errno = EPROTO; die("unknown kernel request"); }
    format(text, capacity, &n, "\n");
}

static int open_retry(const char *path, int flags)
{
    int fd, tries;
    for (tries = 0; tries < 100; ++tries) {
        fd = open(path, flags);
        if (fd >= 0) return fd;
        usleep(100000);
    }
    die(path); return -1;
}

static void broker(int inherited_fixture)
{
    int fixture, wire;
    char outgoing[4096], incoming[8192];
    struct li_packet packet;
    close(inherited_fixture);
    fixture = open_retry("/dev/li_fixture", O_RDWR);
    wire = open_retry("/dev/vport0p1", O_RDWR);
    for (;;) {
        ssize_t n;
        size_t used = 0;
        do n = read(fixture, &packet, sizeof(packet)); while (n < 0 && errno == EINTR);
        if (n != sizeof(packet) || packet.version != LI_VERSION || packet.count > LI_MAX_MSGS) {
            errno = EPROTO; die("kernel request ABI");
        }
        encode_request(&packet, outgoing, sizeof(outgoing));
        printf("LI_REQUEST %s", outgoing);
        write_all(wire, outgoing, strlen(outgoing));
        while (used < sizeof(incoming) - 1) {
            do n = read(wire, incoming + used, 1); while (n < 0 && errno == EINTR);
            if (n != 1) { errno = EPIPE; die("host response EOF"); }
            if (incoming[used++] == '\n') break;
        }
        if (!used || incoming[used - 1] != '\n') { errno = EMSGSIZE; die("host response too long"); }
        incoming[used] = 0;
        printf("LI_RESPONSE %s", incoming);
        decode_reply(incoming, &packet);
        n = write(fixture, &packet, sizeof(packet));
        if (n != sizeof(packet)) die("kernel response ABI");
        if (packet.op == LI_OP_FINISH) break;
    }
    close(wire); close(fixture); _exit(0);
}

static int find_gpio(void)
{
    char path[64];
    for (int attempt = 0; attempt < 50; ++attempt) {
        for (int i = 0; i < 32; ++i) {
            int fd;
            struct gpiochip_info info;
            snprintf(path, sizeof(path), "/dev/gpiochip%d", i);
            fd = open(path, O_RDONLY);
            if (fd < 0) continue;
            if (!ioctl(fd, GPIO_GET_CHIPINFO_IOCTL, &info) && !strcmp(info.label, "mcp23017")) {
                printf("LI_GPIO %s label=%s lines=%u\n", path, info.label, info.lines);
                return fd;
            }
            close(fd);
        }
        usleep(100000);
    }
    errno = ENODEV; die("MCP gpiochip missing"); return -1;
}

static void dump_file(const char *path)
{
    char data[4096];
    int fd = open(path, O_RDONLY);
    ssize_t n;
    if (fd < 0) { printf("LI_DUMP_UNAVAILABLE %s errno=%d\n", path, errno); return; }
    printf("LI_DUMP_BEGIN %s\n", path);
    while ((n = read(fd, data, sizeof(data))) > 0) fwrite(data, 1, n, stdout);
    printf("LI_DUMP_END %s\n", path); close(fd);
}

static unsigned int unmask_count(void)
{
    unsigned int value;
    FILE *file = fopen("/sys/module/kernel_fixture/parameters/irq_unmasks", "r");
    if (!file) die("open parent-unmask counter");
    if (fscanf(file, "%u", &value) != 1) {
        errno = EPROTO; die("parse parent-unmask counter");
    }
    if (fclose(file)) die("close parent-unmask counter");
    return value;
}

int main(int argc, char **argv)
{
    int fixture, gpio, pipes[2], broker_status;
    pid_t child, worker;
    unsigned int condition, unmask_before, first_completion = 0, clock_queries = 0;
    struct gpioevent_request event = { 0 };
    struct gpiohandle_request handle = { 0 };
    struct li_state state = { 0 }, previous = { 0 };
    struct li_summary summary = { 0 };
    long long started, last_change;
    setvbuf(stdout, NULL, _IOLBF, 0);
    if (argc != 2) { fprintf(stderr, "usage: guest none|before|late\n"); return 2; }
    for (condition = 0; condition < 3; ++condition)
        if (!strcmp(argv[1], conditions[condition])) break;
    if (condition == 3) { errno = EINVAL; die("condition argument"); }
    fixture = open_retry("/dev/li_fixture", O_RDWR);
    child = fork();
    if (child < 0) die("fork broker");
    if (!child) broker(fixture);
    if (ioctl(fixture, LI_IOC_PROBE)) die("complete MCP driver probe");
    summary.probe_ok = 1;
    gpio = find_gpio();
    event.lineoffset = 0;
    event.handleflags = GPIOHANDLE_REQUEST_INPUT;
    event.eventflags = GPIOEVENT_REQUEST_RISING_EDGE;
    strcpy(event.consumer_label, "li-event-observer");
    if (ioctl(gpio, GPIO_GET_LINEEVENT_IOCTL, &event)) die("GPA0 rising event request");
    handle.lineoffsets[0] = 1;
    handle.flags = GPIOHANDLE_REQUEST_INPUT;
    handle.lines = 1;
    strcpy(handle.consumer_label, "li-lock-probe");
    if (ioctl(gpio, GPIO_GET_LINEHANDLE_IOCTL, &handle)) die("GPA1 independent input request");
    printf("LI_READY condition=%s event_fd=%d value_fd=%d\n", conditions[condition], event.fd, handle.fd);
    unmask_before = unmask_count();
    printf("RW_CLOCK_BASELINE unmask_before=%u\n", unmask_before);
    if (ioctl(fixture, LI_IOC_ARM, &condition)) die("arm RTL before shared IRQ");
    started = last_change = now_ms();
    /* Observe until actual controller/IRQ traffic settles. A bounded quiet
     * interval is not a hardware deadline; the separate RPC limit is 120 s. */
    for (;;) {
        struct pollfd pfd = { .fd = event.fd, .events = POLLIN };
        int rc = poll(&pfd, 1, clock_queries < 1000 ? 1 : 100);
        if (rc < 0 && errno != EINTR) die("poll GPIO event");
        if (rc > 0 && (pfd.revents & POLLIN)) {
            struct gpioevent_data data;
            if (read(event.fd, &data, sizeof(data)) != sizeof(data)) die("read GPIO event");
            ++summary.notifications;
            summary.event_ids |= 1U << data.id;
            printf("LI_EVENT id=%u timestamp=%llu\n", data.id, (unsigned long long)data.timestamp);
        }
        if (ioctl(fixture, LI_IOC_STATE, &state)) die("fixture state");
        /* CPU and IPC waiting do not advance the RTL clock. After the first
         * shared-parent handler has returned, request 1000 explicit 5 us idle
         * advances. This reaches a 5 ms horizon even when the repaired
         * handler omits further register reads. The counter, query schedule
         * and completion criterion do not depend on the driver revision.
         * After this first completion, queries may coexist with later IRQs;
         * the kernel RPC mutex serializes each with actual I2C transfers. */
        if (!first_completion) {
            unsigned int current = unmask_count();
            if (current < unmask_before) { errno = EPROTO; die("unmask counter regressed"); }
            if (current > unmask_before) {
                first_completion = current;
                printf("RW_CLOCK_BEGIN unmask_before=%u first_completion=%u\n",
                       unmask_before, first_completion);
            }
        }
        if (first_completion && clock_queries < 1000 && !state.broker_busy) {
            unsigned int irq;
            if (ioctl(fixture, LI_IOC_QUERY, &irq)) die("advance bounded simulated clock");
            ++clock_queries;
        }
        if (memcmp(&state, &previous, sizeof(state))) {
            last_change = now_ms(); previous = state;
        }
        if (clock_queries == 1000 && state.parent_irqs && state.shared_services == 1 && !state.broker_busy &&
            now_ms() - last_change >= 1500) break;
        /* Infrastructure wall-time allowance only: slow local co-simulation
         * does not change the 1000 queries or their 5 us simulated quantum. */
        if (now_ms() - started > 3600000) { errno = ETIMEDOUT; die("IRQ observation never settled"); }
    }
    printf("RW_CLOCK_HORIZON queries=%u quantum_clocks=100 unmask_before=%u first_completion=%u unmask_final=%u\n",
           clock_queries, unmask_before, first_completion, unmask_count());
    summary.condition = condition;
    summary.parent_irqs = state.parent_irqs;
    summary.shared_services = state.shared_services;
    summary.irq_level = state.irq_level;
    summary.fixture_xfers = state.xfers;
    summary.masked = state.masked;
    summary.protocol_errors = state.protocol_errors;
    printf("LI_OBSERVATION condition=%s events=%u parent_irqs=%u shared=%u irq=%u masked=%u xfers=%u errors=%u\n",
        conditions[condition], summary.notifications, state.parent_irqs, state.shared_services,
        state.irq_level, state.masked, state.xfers, state.protocol_errors);
    dump_file("/proc/interrupts");
    if (pipe(pipes)) die("pipe lock probe");
    worker = fork();
    if (worker < 0) die("fork lock probe");
    if (!worker) {
        struct gpiohandle_data values = { 0 };
        int result;
        close(pipes[0]);
        result = ioctl(handle.fd, GPIOHANDLE_GET_LINE_VALUES_IOCTL, &values);
        printf("LI_POST_READ result=%d errno=%d GPA1=%u\n", result, result ? errno : 0, values.values[0]);
        write_all(pipes[1], &result, sizeof(result));
        _exit(result ? 2 : 0);
    }
    close(pipes[1]);
    {
        struct pollfd pfd = { .fd = pipes[0], .events = POLLIN };
        int n = poll(&pfd, 1, 10000), result;
        if (n < 0) die("post-read poll");
        if (n > 0 && (pfd.revents & POLLIN)) {
            if (read(pipes[0], &result, sizeof(result)) != sizeof(result)) die("post-read pipe");
            summary.post_read_done = result == 0;
            waitpid(worker, NULL, 0);
        } else {
            char path[128];
            printf("LI_POST_READ_BLOCKED pid=%d observation_ms=10000\n", worker);
            snprintf(path, sizeof(path), "/proc/%d/stack", worker); dump_file(path);
            snprintf(path, sizeof(path), "/proc/%d/status", worker); dump_file(path);
            /* Never unlock, repair or wait forever for the driver under test. */
            kill(worker, SIGKILL);
        }
    }
    printf("LI_SUMMARY {\"condition\":\"%s\",\"notifications\":%u,\"event_ids\":%u,\"probe_ok\":%u,"
        "\"post_read_done\":%u,\"parent_irqs\":%u,\"shared_services\":%u,\"irq_level\":%u,"
        "\"fixture_xfers\":%u,\"masked\":%u,\"protocol_errors\":%u}\n",
        conditions[condition], summary.notifications, summary.event_ids, summary.probe_ok,
        summary.post_read_done, summary.parent_irqs, summary.shared_services, summary.irq_level,
        summary.fixture_xfers, summary.masked, summary.protocol_errors);
    if (ioctl(fixture, LI_IOC_FINISH, &summary)) die("finish transport");
    if (waitpid(child, &broker_status, 0) != child || !WIFEXITED(broker_status) || WEXITSTATUS(broker_status))
        die("broker completion");
    printf("LI_COMPLETE\n");
    /* GPIO descriptor cleanup may issue I2C writes or acquire the authentic
     * intermediate driver's leaked mutex. The measured scenario has ended
     * and the broker has acknowledged FINISH. Power off this disposable guest
     * before closing those descriptors; do not repair or unlock the driver. */
    fflush(NULL);
    reboot(RB_POWER_OFF);
    die("guest poweroff");
    return 2;
}
