// SPDX-License-Identifier: GPL-2.0-only
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <fcntl.h>
#include <glob.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "wire.h"

#define SERIAL "/dev/vport0p1"
#define I2C_DEVICES "/sys/bus/i2c/devices"

static void fail(const char *operation)
{
    perror(operation);
    exit(1);
}

static void protocol_error(const char *operation)
{
    fprintf(stderr, "MATRIX_FIXTURE_ERROR %s\n", operation);
    exit(1);
}

static long long monotonic_ms(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now))
        fail("clock_gettime");
    return (long long)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static void sleep_for_cache_expiry(void)
{
    /* DS1621 compares 750 against ticks at 100 Hz. Cover that cache too. */
    struct timespec remaining = {.tv_sec = 8, .tv_nsec = 100000000};
    while (nanosleep(&remaining, &remaining)) {
        if (errno != EINTR)
            fail("nanosleep");
    }
}

static void broker(int ready, int nack)
{
    const int fixture = open(FIXTURE_PATH, O_RDWR);
    const int serial = open(SERIAL, O_RDWR);
    if (fixture < 0 || serial < 0)
        fail("open fixture and virtio port");
    FILE *input = fdopen(dup(serial), "r");
    FILE *output = fdopen(serial, "w");
    if (!input || !output)
        fail("fdopen virtio streams");
    if (write(ready, "1", 1) != 1)
        fail("ready pipe");
    close(ready);

    for (;;) {
        struct fixture_packet packet;
        char kind;
        unsigned id;
        int result;
        if (read(fixture, &packet, sizeof(packet)) != sizeof(packet))
            fail("read I2C transaction");
        if (fprintf(output, "BUS %u %u %02x %u %u", packet.sequence,
                    packet.phase, packet.address, packet.written, packet.length) < 0)
            fail("emit request");
        for (int i = 0; i < packet.written; i++)
            fprintf(output, " %02x", packet.data[i]);
        if (fprintf(output, "\n") < 0 || fflush(output))
            fail("flush request");
        if (fscanf(input, " %c %u %d", &kind, &id, &result) != 3 ||
            kind != 'R' || id != packet.sequence ||
            (result != 0 && result != 1))
            protocol_error("invalid simulator reply");
        if (packet.length && !result) {
            for (unsigned i = 0; i < packet.length; ++i) {
                unsigned value;
                if (fscanf(input, "%x", &value) != 1 || value > 255)
                    protocol_error("invalid received byte");
                packet.data[i] = value;
            }
        }
        packet.status = result == 0 ? 1 : -nack;
        if (write(fixture, &packet, sizeof(packet)) != sizeof(packet))
            fail("reply to I2C transaction");
    }
}

static void join_path(char *dest, size_t size, const char *parent, const char *leaf)
{
    int used = snprintf(dest, size, "%s/%s", parent, leaf);
    if (used < 0 || (size_t)used >= size)
        protocol_error("sysfs path exceeds storage");
}

static void read_sample(const char *hwmon, const char *label, const char *attribute)
{
    char path[256], value[80];
    join_path(path, sizeof(path), hwmon, attribute);
    int fd = open(path, O_RDONLY);
    if (fd < 0)
        fail("open hwmon sample");
    ssize_t used = read(fd, value, sizeof(value) - 1);
    int error = used < 0 ? errno : 0;
    close(fd);
    if (used < 0) {
        printf("MATRIX_SAMPLE %s errno=%d ms=%lld\n",
               label, error, monotonic_ms());
        return;
    }
    value[used] = '\0';
    char *end;
    errno = 0;
    long reading = strtol(value, &end, 10);
    if (errno || end == value || strcmp(end, "\n"))
        protocol_error("invalid hwmon sample");
    printf("MATRIX_SAMPLE %s errno=0 value=%ld ms=%lld\n",
           label, reading, monotonic_ms());
}

static unsigned locate_adapter(void)
{
    glob_t adapters;
    if (glob(I2C_DEVICES "/i2c-*", 0, NULL, &adapters))
        protocol_error("no virtual adapter");
    unsigned number = 0, found = 0;
    for (size_t i = 0; i < adapters.gl_pathc; ++i) {
        char path[256], name[80];
        join_path(path, sizeof(path), adapters.gl_pathv[i], "name");
        FILE *file = fopen(path, "r");
        if (!file)
            continue;
        char *line = fgets(name, sizeof(name), file);
        fclose(file);
        if (!line || strcmp(name, FIXTURE_I2C_NAME "\n"))
            continue;
        const char *leaf = strrchr(adapters.gl_pathv[i], '/');
        if (!leaf || sscanf(leaf, "/i2c-%u", &number) != 1)
            protocol_error("malformed adapter number");
        ++found;
    }
    globfree(&adapters);
    if (found != 1)
        protocol_error("expected one Buscraft I2C adapter");
    return number;
}

static void bind_driver(unsigned bus, const char *name_expected, unsigned addr)
{
    char create[64];
    int count = snprintf(create, sizeof(create), "%s 0x%02x\n", name_expected, addr);
    if (count < 0 || (unsigned)count >= sizeof(create))
        protocol_error("bad device");
    char path[256];
    snprintf(path, sizeof(path), I2C_DEVICES "/i2c-%u/new_device", bus);
    int fd = open(path, O_WRONLY);
    if (fd < 0 || write(fd, create, count) != count)
        fail("instantiate client");
    close(fd);
    char link[256];
    snprintf(path, sizeof(path), I2C_DEVICES "/%u-%04x/driver", bus, addr);
    ssize_t used = readlink(path, link, sizeof(link) - 1);
    if (used < 0)
        fail("find bound driver");
    link[used] = '\0';
    const char *name = strrchr(link, '/');
    if (!name || strcmp(name + 1, name_expected))
        protocol_error("device bound to unexpected driver");
    printf("MATRIX_DRIVER %s\n", name + 1);
}

int main(int argc, char **argv)
{
    if (argc != 5)
        protocol_error("expected driver, address, phases and errno");
    unsigned addr = strtoul(argv[2], NULL, 0);
    int phases = 6, sign = atoi(argv[3]), nack = atoi(argv[4]);
    if (sign != 1 && sign != -1) protocol_error("limit order");
    int ready[2];
    char success;
    glob_t matches;
    setvbuf(stdout, NULL, _IOLBF, 0);
    if (pipe(ready))
        fail("pipe");
    pid_t pid = fork();
    if (pid < 0)
        fail("fork");
    if (pid == 0) {
        close(ready[0]);
        broker(ready[1], nack);
        return 1;
    }
    close(ready[1]);
    if (read(ready[0], &success, 1) != 1 || success != '1')
        fail("broker readiness");
    close(ready[0]);

    unsigned bus = locate_adapter();
    bind_driver(bus, argv[1], addr);
    char path[256], base[256];
    snprintf(base, sizeof(base), I2C_DEVICES "/%u-%04x", bus, addr);
    const char *attribute = "temp1_input";
    if (!strcmp(argv[1], "bh1750"))
        attribute = "iio:device*/in_illuminance_raw";
    if (!strcmp(argv[1], "adc081c"))
        attribute = "iio:device*/in_voltage_raw";
    if (!strcmp(argv[1], "max127") || !strcmp(argv[1], "ads7828") ||
        !strcmp(argv[1], "mcp3021"))
        attribute = "in0_input";
    char relative[160];
    join_path(relative, sizeof(relative), "hwmon/hwmon*", attribute);
    join_path(path, sizeof(path), base, relative);
    int status = glob(path, 0, NULL, &matches);
    if (status == GLOB_NOMATCH) {
        globfree(&matches);
        join_path(path, sizeof(path), base, attribute);
        status = glob(path, 0, NULL, &matches);
    }
    if (status || matches.gl_pathc != 1)
        protocol_error("expected one sensor input");
    char *leaf = strrchr(matches.gl_pathv[0], '/');
    printf("MATRIX_ATTRIBUTE %s\n", leaf + 1);
    *leaf = '\0';
    for (int i = 1; i <= phases; ++i) {
        char label[24];
        snprintf(label, sizeof(label), "%d", i);
        FILE *f = fopen("/sys/module/fixture/parameters/phase", "w");
        if (!f || fprintf(f, "%d\n", i) < 0 || fclose(f))
            fail("tag request");
        if (i >= 3) {
            int limit = ((i == 3 || i == 6) ? sign : -sign) * 10000;
            char target[256], value[32];
            join_path(target, sizeof(target), matches.gl_pathv[0], "temp1_min");
            int fd = open(target, O_WRONLY);
            int count = snprintf(value, sizeof(value), "%d\n", limit);
            if (fd < 0 || write(fd, value, count) != count || close(fd))
                fail("set limit");
            printf("MATRIX_LIMIT %d value=%d\n", i, limit);
        }
        sleep_for_cache_expiry();
        read_sample(matches.gl_pathv[0], label, leaf + 1);
    }
    globfree(&matches);
    if (kill(pid, SIGTERM) || waitpid(pid, NULL, 0) != pid)
        fail("stop broker");
    puts("MATRIX_GUEST_COMPLETE");
    return 0;
}
