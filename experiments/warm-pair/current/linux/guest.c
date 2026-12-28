// SPDX-License-Identifier: GPL-2.0-only
/* The child relays single slots. When discovery finishes the parent reports
 * inventory and waits for the host to switch connectivity. Then it reads
 * each discovered thermometer's temperature once, leaving the relay active. */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define BASE "/sys/bus/w1/devices/"

static void fail(const char *msg)
{
    perror(msg);
    exit(2);
}

static const char *attr(const char *name)
{
    static char buf[4097];
    char path[128];
    snprintf(path, sizeof(path), BASE "w1_bus_master1/w1_master_%s", name);
    int fd = open(path, O_RDONLY);
    if (fd < 0) fail(path);
    ssize_t n = read(fd, buf, sizeof(buf));
    if (n <= 0 || n >= 4096 || buf[n - 1] != '\n') fail(path);
    close(fd);
    buf[n] = 0;
    return buf;
}

static void relay(int slot, int host)
{
    char c;
    while (read(slot, &c, 1) == 1 && write(host, &c, 1) == 1 &&
           read(host, &c, 1) == 1 && write(slot, &c, 1) == 1) {}
    perror("slot transport");
    kill(getppid(), SIGKILL);
    _exit(3);
}

static void report(int host, char marker, const char *extra)
{
    /* All inventory snapshots use sysfs values verbatim. The child is
     * blocked waiting for a new slot, so it never consumes this ack. */
    char msg[10000], ack;
    int n = snprintf(msg, sizeof(msg), "%cW1 search %s", marker, attr("search"));
    n += snprintf(msg+n, sizeof(msg)-n, "W1 attempts %s", attr("attempts"));
    n += snprintf(msg+n, sizeof(msg)-n, "W1 max_slave_count %s", attr("max_slave_count"));
    n += snprintf(msg+n, sizeof(msg)-n, "W1 slave_count %s", attr("slave_count"));
    n += snprintf(msg+n, sizeof(msg)-n, "W1 slaves begin\n%sW1 slaves end\n%s!", attr("slaves"), extra);
    if (n <= 0 || (size_t)n >= sizeof(msg) ||
        write(host, msg, n) != n || read(host, &ack, 1) != 1 || ack != 'K')
        fail("sysfs report");
}

static void read_one(int host, const char *name)
{
    char path[128], raw[4097], extra[4608];
    snprintf(path, sizeof(path), BASE "%.15s/temperature", name);
    int fd = open(path, O_RDONLY);
    if (fd < 0) fail(path);
    ssize_t n = read(fd, raw, sizeof(raw) - 1);
    int err = n < 0 ? errno : 0;
    close(fd);
    if (n == 4096) fail("temperature data may be truncated");
    raw[n < 0 ? 0 : n] = 0;
    snprintf(extra, sizeof(extra),
             "W1 read %s\nW1 bytes %zd errno %d\nW1 temperature begin\n%sW1 temperature end\n",
             path, n, err, raw);
    report(host, '%', extra);
}

static int cmp_names(const void *a, const void *b)
{
    return strcmp(a, b);
}

int main(void)
{
    int host = open("/dev/vport0p1", O_RDWR);
    if (host < 0) fail("virtio");
    int slot = open("/dev/w1_slots", O_RDWR);
    if (slot < 0) fail("master");
    pid_t child = fork();
    if (child < 0) fail("fork");
    if (!child) relay(slot, host);

    while (!strcmp(attr("search"), "1\n")) {
        const struct timespec wait = { .tv_nsec = 1000000 };
        nanosleep(&wait, NULL);
    }
    report(host, '@', "");
    const char *inventory = attr("slaves");
    size_t count = strlen(inventory) / 16;
    char names[2][16];
    if (count == 0 || count > 2 || strlen(inventory) != count*16)
        fail("expected one or two family 26 slaves");
    for (size_t i = 0; i < count; ++i) {
        const char *name = inventory + i*16;
        if (strncmp(name, "26-", 3) || name[15] != '\n' ||
            strspn(name + 3, "0123456789abcdef") != 12)
            fail("bad thermometer ID");
        memcpy(names[i], name, 15);
        names[i][15] = 0;
    }
    qsort(names, count, sizeof(names[0]), cmp_names);
    for (size_t i = 0; i < count; ++i)
        read_one(host, names[i]);

    int status;
    if (kill(child, SIGTERM) || waitpid(child, &status, 0) != child ||
        !WIFSIGNALED(status) || WTERMSIG(status) != SIGTERM)
        fail("relay exit");
    report(host, '!', "");
    close(slot);
    close(host);
    return 0;
}
