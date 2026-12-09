// SPDX-License-Identifier: GPL-2.0-only
/* Broker/parser reused from experiments/short_pulse_linux/guest.c.
 * New generic I2C application uses real i2c-dev I2C_RDWR, records errno,
 * reconnects the separate approval path, then retries through the kernel.
 * No MCP23017 driver is probed and no GPIO/IRQ outcome is measured here.
 * One application binary covers four cases; the deliberate stale-payload control uses a separate binary.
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
#include <linux/i2c-dev.h>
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
        if (packet.id == 1) {
            struct li_packet invalid = packet;
            invalid.status = (int)invalid.count + 1;
            errno = 0;
            n = write(fixture, &invalid, sizeof(invalid));
            if (n != -1 || errno != EPROTO) die("oversized positive adapter status accepted");
            printf("SHR_FIXTURE_CONTROL oversized_positive_status_rejected errno=%d\n", errno);
            invalid = packet;
            invalid.id += 100;
            errno = 0;
            n = write(fixture, &invalid, sizeof(invalid));
            if (n != -1 || errno != EPROTO) die("wrong-id adapter response accepted");
            printf("SHR_FIXTURE_CONTROL wrong_response_id_rejected errno=%d\n", errno);
            errno = 0;
            n = write(fixture, &packet, sizeof(packet) - 1);
            if (n != -1 || errno != EINVAL) die("partial adapter response accepted");
            printf("SHR_FIXTURE_CONTROL partial_response_rejected errno=%d\n", errno);
        }
        n = write(fixture, &packet, sizeof(packet));
        if (n != sizeof(packet)) die("kernel response ABI");
        if (packet.op == LI_OP_FINISH) break;
    }
    close(wire); close(fixture); _exit(0);
}

/* Real userspace I2C calls through i2c-dev and the unchanged kernel adapter.
 * The app logs actual results; it does not know the selected fault case. */
int main(void)
{
    int fixture, bus, child_status;
    pid_t child;
    unsigned int irq;
    struct li_summary summary = {0};
    setvbuf(stdout, NULL, _IOLBF, 0);
    fixture = open_retry("/dev/li_fixture", O_RDWR);
    child = fork();
    if (child < 0) die("fork broker");
    if (!child) broker(fixture);
    bus = open_retry("/dev/i2c-0", O_RDWR);
    for (int attempt = 0; attempt < 2; ++attempt) {
        unsigned char payload[] = {0x00, 0x5a};
#ifndef REPLAY_OLD_PAYLOAD
        if (attempt) { payload[0] = 0x01; payload[1] = 0xa5; }
#endif
        struct i2c_msg message = {.addr=0x20, .len=2, .buf=payload};
        struct i2c_rdwr_ioctl_data transfer = {.msgs=&message, .nmsgs=1};
        int result, error;
        printf("SHR_SESSION {\"phase\":\"%s\",\"pid\":%ld,\"fd\":%d,\"payload\":[%u,%u]}\n",
               attempt ? "retry" : "initial", (long)getpid(), bus, payload[0], payload[1]);
        errno = 0;
        result = ioctl(bus, I2C_RDWR, &transfer);
        error = result < 0 ? errno : 0;
        printf("SHR_RESULT {\"phase\":\"%s\",\"return\":%d,\"errno\":%d}\n",
               attempt ? "retry" : "initial", result, error);
        if (!attempt && ioctl(fixture, LI_IOC_QUERY, &irq)) die("reconnect and selected-engine rearm");
    }
    if (ioctl(fixture, LI_IOC_FINISH, &summary)) die("finish transport");
    if (waitpid(child, &child_status, 0) != child || !WIFEXITED(child_status) || WEXITSTATUS(child_status))
        die("broker completion");
    printf("SHR_COMPLETE\n");
    fflush(NULL);
    reboot(RB_POWER_OFF);
    die("guest poweroff");
    return 2;
}
