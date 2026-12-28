// SPDX-License-Identifier: GPL-2.0-only
/* Relay one byte in each direction. The parent obtains the final Linux
 * inventory from sysfs only when the kernel reports no searches left.
 */
#define _POSIX_C_SOURCE 200809L
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <signal.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>

static const char base[] = "/sys/bus/w1/devices/w1_bus_master1/w1_master_";

static void fail(const char *msg)
{
    perror(msg);
    exit(2);
}

static const char *attr(const char *name)
{
    static char buf[4096];
    char path[128];
    snprintf(path, sizeof(path), "%s%s", base, name);
    int fd = open(path, O_RDONLY);
    if (fd < 0) fail(path);
    ssize_t n = read(fd, buf, sizeof(buf));
    if (n <= 0 || n == sizeof(buf) || buf[n - 1] != '\n') fail(path);
    close(fd);
    buf[n] = 0;
    return buf;
}

static void relay(int slot, int host)
{
    char c;
    while (read(slot, &c, 1) == 1 && write(host, &c, 1) == 1 &&
           read(host, &c, 1) == 1 && write(slot, &c, 1) == 1) {}
    /* Never report a broken channel as an absent device. */
    perror("slot transport");
    kill(getppid(), SIGKILL);
    _exit(3);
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
    int status;
    if (kill(child, SIGTERM) || waitpid(child, &status, 0) != child ||
        !WIFSIGNALED(status) || WTERMSIG(status) != SIGTERM)
        fail("relay exit");
    /* The kernel console can interleave printk with user writes. Report
     * the exact sysfs data on the now-idle virtio stream and wait for ack. */
    char msg[4608], ack;
    int len = snprintf(msg, sizeof(msg), "!W1 search %s", attr("search"));
    len += snprintf(msg + len, sizeof(msg) - len, "W1 attempts %s", attr("attempts"));
    len += snprintf(msg + len, sizeof(msg) - len, "W1 max_slave_count %s", attr("max_slave_count"));
    len += snprintf(msg + len, sizeof(msg) - len, "W1 slave_count %s", attr("slave_count"));
    len += snprintf(msg + len, sizeof(msg) - len, "W1 slaves begin\n%sW1 slaves end\n!", attr("slaves"));
    if (len <= 0 || (size_t)len >= sizeof(msg) ||
        write(host, msg, len) != len || read(host, &ack, 1) != 1 || ack != 'K')
        fail("sysfs report");
    close(slot);
    close(host);
    return 0;
}
