/* SPDX-License-Identifier: Apache-2.0 */
/* Native transport/scheduler shim for unchanged Apache-2.0 Zephyr excerpts.
 *
 * stdout: JSON lines with op=time/write/write_read/sleep/final.
 * stdin: exactly one reply per non-final request:
 *   time       -> TIME <integer virtual milliseconds>
 *   write/read -> IO <0 or negative errno> <virtual milliseconds> <byte 0..255>
 *   sleep      -> SLEEP <virtual milliseconds after simulated sleep>
 *
 * The parent runs wire traffic and supplies observed return values. This file
 * implements neither EEPROM behavior nor retry logic. All requests flush; each
 * reply has a 120-second wall-clock liveness bound and a fixed line size. No
 * wall-clock sleep implements virtual time. The driver invocation has a
 * 256-request ceiling, in addition to the experiment's simulated watchdog.
 */

#include <inttypes.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>

#ifndef DRIVER_VARIANT
#error "Build with a named pinned source variant"
#endif

/* Minimal layouts expose only fields needed by the extracted functions.
 * This is not a Zephyr ABI. Arithmetic macros cover the positive, page-size-1
 * and address-width-8 workload; the unused 16-bit conversion is provided only
 * so the authentic alternative branch can compile without modification.
 */
struct device { const void *config_info; void *driver_data; };
struct eeprom_at2x_config {
    uint16_t bus_addr;
    size_t size;
    size_t pagesize;
    uint8_t addr_width;
    uint16_t timeout;
};
struct eeprom_at2x_data { struct device *bus_dev; };

#define BIT_MASK(n) ((UINT32_C(1) << (n)) - UINT32_C(1))
#define ROUND_UP(x, a) ((((x) + (a) - 1) / (a)) * (a))
#define K_MSEC(value) ((int64_t)(value))

static unsigned requests, write_attempts, read_attempts, sleep_calls;
static int64_t last_ms;

static void fail(const char *reason)
{
    fprintf(stderr, "AT24 bridge failure: %s\n", reason);
    exit(2);
}

static void begin_request(void)
{
    if (++requests > 256)
        fail("request limit exceeded");
}

static void receive_line(char *line, size_t size)
{
    if (fflush(stdout) != 0)
        fail("stdout flush failed");
    alarm(120);
    if (fgets(line, (int)size, stdin) == NULL)
        fail("parent closed response stream");
    alarm(0);
    if (strchr(line, '\n') == NULL)
        fail("response line is truncated or overlong");
}

static void accept_time(int64_t now)
{
    if (now < last_ms || now > 1000)
        fail("virtual clock moved backwards or exceeded bridge bound");
    last_ms = now;
}

static int64_t k_uptime_get(void)
{
    char line[256], extra;
    int64_t now;
    begin_request();
    puts("{\"op\":\"time\"}");
    receive_line(line, sizeof(line));
    if (sscanf(line, "TIME %" SCNd64 " %c", &now, &extra) != 1)
        fail("expected TIME response");
    accept_time(now);
    return now;
}

static void k_sleep(int64_t milliseconds)
{
    char line[256], extra;
    int64_t now;
    if (milliseconds != 1)
        fail("unexpected upstream sleep request");
    begin_request();
    ++sleep_calls;
    printf("{\"op\":\"sleep\",\"request_ms\":%" PRId64 "}\n", milliseconds);
    receive_line(line, sizeof(line));
    if (sscanf(line, "SLEEP %" SCNd64 " %c", &now, &extra) != 1)
        fail("expected SLEEP response");
    if (now < last_ms + milliseconds)
        fail("simulated sleep returned before requested interval");
    accept_time(now);
}

static int receive_io(uint8_t *byte)
{
    char line[256], extra;
    int result;
    unsigned value;
    int64_t now;
    receive_line(line, sizeof(line));
    if (sscanf(line, "IO %d %" SCNd64 " %u %c", &result, &now, &value, &extra) != 3)
        fail("expected IO response");
    if (result > 0 || result < -4095 || value > 255)
        fail("invalid IO return or byte");
    accept_time(now);
    if (result == 0 && byte != NULL)
        *byte = (uint8_t)value;
    return result;
}

static int i2c_write(struct device *bus, const uint8_t *bytes,
                     size_t length, uint16_t address)
{
    (void)bus;
    if (address != 0x50 || length != 2)
        fail("unsupported driver write shape");
    begin_request();
    ++write_attempts;
    printf("{\"op\":\"write\",\"addr\":%u,\"tx\":[%u,%u]}\n",
           (unsigned)address, (unsigned)bytes[0], (unsigned)bytes[1]);
    return receive_io(NULL);
}

static int i2c_write_read(struct device *bus, uint16_t address,
                          const void *write_buffer, size_t write_length,
                          void *read_buffer, size_t read_length)
{
    const uint8_t *bytes = write_buffer;
    (void)bus;
    if (address != 0x50 || write_length != 1 || read_length != 1)
        fail("unsupported driver read shape");
    begin_request();
    ++read_attempts;
    printf("{\"op\":\"write_read\",\"addr\":%u,\"tx\":[%u],\"read_len\":1}\n",
           (unsigned)address, (unsigned)bytes[0]);
    return receive_io(read_buffer);
}

static void sys_put_be16(uint16_t value, uint8_t *bytes)
{
    bytes[0] = (uint8_t)(value >> 8);
    bytes[1] = (uint8_t)value;
}

/* Generated include retains its original copyright and contains only exact,
 * hash-pinned function texts; read/write retry decisions remain upstream C.
 */
#include "at24_driver_extracted.inc"

int main(void)
{
    const struct eeprom_at2x_config config = {
        .bus_addr = 0x50, .size = 16, .pagesize = 1,
        .addr_width = 8, .timeout = 4,
    };
    struct device bus = {0};
    struct eeprom_at2x_data data = {.bus_dev = &bus};
    struct device device = {.config_info = &config, .driver_data = &data};
    const uint8_t value = 0xCA;
    uint8_t read_byte = 0x35;
    int write_ret = eeprom_at24_write(&device, 3, &value, 1);
    int read_ret = -777; /* Read not invoked if the write failed. */
    bool read_called = write_ret == 1;
    if (read_called)
        read_ret = eeprom_at24_read(&device, 3, &read_byte, 1);
    printf("{\"op\":\"final\",\"variant\":\"%s\",\"write_ret\":%d,"
           "\"read_called\":%s,\"read_ret\":%d,\"read_byte\":%u,"
           "\"write_attempts\":%u,\"read_attempts\":%u,\"sleep_calls\":%u,"
           "\"requests\":%u,\"virtual_ms\":%" PRId64 "}\n",
           DRIVER_VARIANT, write_ret, read_called ? "true" : "false", read_ret,
           (unsigned)read_byte, write_attempts, read_attempts, sleep_calls,
           requests, last_ms);
    if (fflush(stdout) != 0)
        fail("final stdout flush failed");
    return 0;
}
