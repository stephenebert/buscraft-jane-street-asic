// SPDX-License-Identifier: Apache-2.0
// A PTY gives the unmodified slcan driver its serial endpoint. The guest
// supervisor forwards its bytes to QEMU stdio and collects candump output.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/sockios.h>
#include <linux/tty.h>
#include <net/if.h>
#include <poll.h>
#include <pty.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <termios.h>
#include <unistd.h>

static void fail(const char *what)
{
    fprintf(stderr, "FAIL %s (%s)\n", what, strerror(errno));
    exit(1);
}

static int ready(int fd, int timeout)
{
    struct pollfd p = { .fd = fd, .events = POLLIN };
    int n;
    do {
        n = poll(&p, 1, timeout);
    } while (n < 0 && errno == EINTR);
    if (n < 0 || (n && !(p.revents & POLLIN)))
        fail("poll");
    return n;
}

static void read_line(int fd, char *s, size_t cap, char end)
{
    for (size_t i = 0; i + 1 < cap; ++i) {
        if (!ready(fd, 5000) || read(fd, s + i, 1) != 1)
            fail("read line");
        if (s[i] == end) {
            s[i] = 0;
            return;
        }
    }
    fail("line too long");
}

static long counter(const char *field)
{
    char path[128];
    long n;
    snprintf(path, sizeof(path), "/sys/class/net/can0/statistics/%s", field);
    FILE *f = fopen(path, "r");
    if (!f || fscanf(f, "%ld", &n) != 1)
        fail(path);
    fclose(f);
    return n;
}

static void statistics(void)
{
    printf("COUNTS tx=%ld rx=%ld dropped=%ld errors=%ld\n",
           counter("tx_packets"), counter("rx_packets"),
           counter("rx_dropped"), counter("rx_errors"));
}

static int attach_driver(int *slave)
{
    int master, discipline = N_SLCAN;
    struct termios tty;
    char name[IFNAMSIZ] = {0};
    if (openpty(&master, slave, NULL, NULL, NULL) < 0 ||
        tcgetattr(*slave, &tty) < 0)
        fail("open PTY");
    cfmakeraw(&tty);
    if (tcsetattr(*slave, TCSANOW, &tty) < 0 ||
        ioctl(*slave, TIOCSETD, &discipline) < 0 ||
        ioctl(*slave, SIOCGIFNAME, name) < 0 ||
        ioctl(*slave, TIOCGETD, &discipline) < 0 ||
        discipline != N_SLCAN || strcmp(name, "slcan0"))
        fail("attach N_SLCAN");
    printf("ATTACHED line=%d dev=%s\n", discipline, name);
    if (system("ip link set slcan0 name can0 && ip link set can0 up && ip link show can0"))
        fail("ip link");
    return master;
}

static int start_monitor(pid_t *child)
{
    int p[2];
    if (pipe(p) < 0 || (*child = fork()) < 0)
        fail("start candump");
    if (*child == 0) {
        close(p[0]);
        if (dup2(p[1], STDOUT_FILENO) < 0)
            fail("dup");
        close(p[1]);
        execl("/bin/candump", "candump", "-x", "can0,555:C00007FF", (char *)NULL);
        fail("candump");
    }
    close(p[1]);
    // Wait for the kernel to register the exact standard-frame filter.
    for (int i = 0; i < 500; ++i) {
        FILE *f = fopen("/proc/net/can/rcvlist_sff", "r");
        if (!f)
            fail("CAN filters");
        char line[512];
        while (fgets(line, sizeof(line), f)) {
            if (strstr(line, "can0") && strstr(line, "555")) {
                fclose(f);
                printf("MONITOR candump -x can0,555:C00007FF\n");
                return p[0];
            }
        }
        fclose(f);
        usleep(10000);
    }
    fail("candump filter registration");
    return -1;
}

int main(void)
{
    int slave;
    pid_t child;
    char line[80], response[256];
    setbuf(stdout, NULL);
    int master = attach_driver(&slave);
    int monitor = start_monitor(&child);
    statistics();
    puts("READY");

    while (fgets(line, sizeof(line), stdin)) {
        line[strcspn(line, "\r\n")] = 0;
        if (strlen(line) == 8 && !strncmp(line, "T ", 2) &&
            strspn(line + 2, "0123456789ABCDEF") == 3 && line[5] == '#' &&
            strspn(line + 6, "0123456789ABCDEF") == 2 && line[2] < '8' &&
            strncmp(line + 2, "555", 3)) {
            char cmd[64];
            snprintf(cmd, sizeof(cmd), "cansend can0 %.6s", line + 2);
            if (system(cmd))
                fail("cansend");
            read_line(master, response, sizeof(response), '\r');
            printf("SERIAL %s CR\n", response);
        } else if (strlen(line) == 9 && !strncmp(line, "R t5551", 7) &&
                   strspn(line + 7, "0123456789ABCDEF") == 2) {
            line[9] = '\r';
            if (write(master, line + 2, 8) != 8)
                fail("return serial data");
            read_line(monitor, response, sizeof(response), '\n');
            printf("CANDUMP %s\n", response);
        } else if (!strcmp(line, "Q") || !strcmp(line, "END")) {
            if (ready(monitor, 50) || ready(master, 0))
                fail("unexpected pending data");
            statistics();
            if (!strcmp(line, "END")) {
                if (kill(child, SIGINT) < 0 || waitpid(child, NULL, 0) != child)
                    fail("stop candump");
                puts("DONE");
                return 0;
            }
            puts("QUIET");
        } else {
            fail("invalid console command");
        }
    }
    fail("unexpected console EOF");
}
