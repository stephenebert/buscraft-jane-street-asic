/* SPDX-License-Identifier: Apache-2.0
 * Documented callback adapter; the complete upstream driver is a separate TU.
 * Supported workload only: address 0x50, one-byte 8-bit offset 3, value 0xCA.
 * Driver logic and returned bytes are not emulated here.
 */
#include "driver_at24cxx.h"
#include <inttypes.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

static unsigned requests, writes, reads, delays;
static int64_t last_ms;

static void fail(const char *message)
{
    fprintf(stderr, "Portable AT24 bridge: %s\n", message);
    exit(2);
}

static void begin(void)
{
    if (++requests > 256) fail("request budget exceeded");
}

static void receive(char *line, size_t capacity)
{
    if (fflush(stdout) != 0) fail("stdout flush failed");
    alarm(120);
    if (!fgets(line, (int)capacity, stdin)) fail("parent closed reply stream");
    alarm(0);
    if (!strchr(line, '\n')) fail("truncated reply");
}

static void accept_time(int64_t now)
{
    if (now < last_ms || now > 1000) fail("invalid virtual time");
    last_ms = now;
}

static uint8_t receive_io(uint8_t *byte)
{
    char line[256], extra;
    int result;
    unsigned value;
    int64_t now;
    receive(line, sizeof(line));
    if (sscanf(line, "IO %d %" SCNd64 " %u %c", &result, &now, &value, &extra) != 3
        || (result != 0 && result != -5) || value > 255) fail("invalid IO reply");
    accept_time(now);
    if (result == 0 && byte) *byte = (uint8_t)value;
    return result != 0;
}

static uint8_t init_bus(void) { return 0; }
static uint8_t deinit_bus(void) { return 0; }

static uint8_t read8(uint8_t address, uint8_t reg, uint8_t *buffer, uint16_t length)
{
    if (address != 0xA0 || reg != 3 || length != 1 || !buffer)
        fail("unsupported 8-bit read shape");
    begin(); ++reads;
    printf("{\"op\":\"write_read\",\"addr\":%u,\"tx\":[%u],\"read_len\":1}\n",
           (unsigned)(address >> 1), (unsigned)reg);
    return receive_io(buffer);
}

static uint8_t write8(uint8_t address, uint8_t reg, uint8_t *buffer, uint16_t length)
{
    if (address != 0xA0 || reg != 3 || length != 1 || !buffer || buffer[0] != 0xCA)
        fail("unsupported 8-bit write shape");
    begin(); ++writes;
    printf("{\"op\":\"write\",\"addr\":%u,\"tx\":[%u,%u]}\n",
           (unsigned)(address >> 1), (unsigned)reg, (unsigned)buffer[0]);
    return receive_io(NULL);
}

static uint8_t unsupported16(uint8_t address, uint16_t reg, uint8_t *buffer, uint16_t length)
{
    (void)address; (void)reg; (void)buffer; (void)length;
    fail("16-bit address callback is outside this fixture");
    return 1;
}

static void delay_ms(uint32_t milliseconds)
{
    char line[256], extra;
    int64_t now;
    if (milliseconds > 10) fail("delay exceeds the bounded profile");
    begin(); ++delays;
    printf("{\"op\":\"sleep\",\"request_ms\":%" PRIu32 "}\n", milliseconds);
    receive(line, sizeof(line));
    if (sscanf(line, "SLEEP %" SCNd64 " %c", &now, &extra) != 1
        || now < last_ms + milliseconds) fail("invalid delay response");
    accept_time(now);
}

static void debug_print(const char *const format, ...)
{
    va_list args;
    va_start(args, format);
    vfprintf(stderr, format, args);
    va_end(args);
}

int main(void)
{
    at24cxx_handle_t driver = {0};
    driver.iic_init = init_bus;
    driver.iic_deinit = deinit_bus;
    driver.iic_read = read8;
    driver.iic_write = write8;
    driver.iic_read_address16 = unsupported16;
    driver.iic_write_address16 = unsupported16;
    driver.delay_ms = delay_ms;
    driver.debug_print = debug_print;
    int type_ret = at24cxx_set_type(&driver, AT24C01);
    int address_ret = at24cxx_set_addr_pin(&driver, AT24CXX_ADDRESS_A000);
    int init_ret = at24cxx_init(&driver);
    if (type_ret || address_ret || init_ret) fail("driver initialization failed");
    uint8_t value = 0xCA, received = 0x35;
    int write_ret = at24cxx_write(&driver, 3, &value, 1);
    int read_ret = write_ret == 0 ? at24cxx_read(&driver, 3, &received, 1) : -777;
    int deinit_ret = at24cxx_deinit(&driver);
    printf("{\"op\":\"final\",\"variant\":\"libdriver-complete\","
           "\"type_ret\":%d,\"address_ret\":%d,\"init_ret\":%d,\"deinit_ret\":%d,"
           "\"write_ret\":%d,\"read_ret\":%d,\"read_byte\":%u,"
           "\"write_attempts\":%u,\"read_attempts\":%u,\"sleep_calls\":%u,"
           "\"requests\":%u,\"virtual_ms\":%" PRId64 "}\n",
           type_ret, address_ret, init_ret, deinit_ret, write_ret, read_ret,
           (unsigned)received, writes, reads, delays, requests, last_ms);
    if (fflush(stdout) != 0) fail("final flush failed");
    return 0;
}
