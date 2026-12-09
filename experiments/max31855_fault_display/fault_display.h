/* SPDX-License-Identifier: GPL-2.0-only */
/* Opt-in MAX31855 wire-frame interpretation for the pinned IIO layout.
 * Derived application links Linux tools/iio (Jonathan Cameron, 2008).
 * MAX31855 Rev 5 datasheet, Tables 2-3: D16 = OR(D2:D0); D17/D3 = 0.
 */
#ifndef MAX31855_FAULT_DISPLAY_H
#define MAX31855_FAULT_DISPLAY_H
#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>
#include "iio_utils.h"

/* Shared acquisition gate: 1 is complete scans, 0 is retry, negative is fatal.
 * The main prints partial bytes before cleanup; it never floors a short scan. */
static int max31855_read_result(ssize_t count, int error)
{
    if (count < 0)
        return error == EAGAIN || error == EINTR ? 0 : error ? -error : -EIO;
    if (!count)
        return -ENODATA;
    return count % 4 ? -EBADMSG : 1;
}

static int max31855_layout(const char *device, const struct iio_channel_info *c,
                          int count)
{
    if (!device || strcmp(device, "maxim_thermocouple") || !c || count != 2)
        return -EINVAL;
    for (int i = 0; i < 2; ++i) {
        const char *name = i ? "in_temp_ambient" : "in_temp";
        if (!c[i].name || strcmp(c[i].name, name) || !c[i].generic_name ||
            strcmp(c[i].generic_name, "in_temp") || c[i].index != (unsigned)i ||
            c[i].bytes != 2 || c[i].bits_used != (unsigned)(i ? 12 : 14) ||
            c[i].shift != (unsigned)(i ? 4 : 2) || c[i].mask != (uint64_t)(i ? 4095 : 16383) ||
            c[i].be != 1 || c[i].is_signed != 1 || c[i].offset != 0.0f ||
            c[i].scale != (i ? 62.5f : 250.0f))
            return -EINVAL;
    }
    return 0;
}

static int max31855_format(const uint8_t *data, size_t bytes, char *output,
                          size_t capacity)
{
    uint32_t word;
    unsigned detail, summary, reserved;
    int tc, ambient, n;
    const char *status, *issue;
    char labels[64] = "";
    if (!data || bytes != 4 || !output || !capacity)
        return -EINVAL;
    word = ((uint32_t)data[0] << 24) | ((uint32_t)data[1] << 16) |
           ((uint32_t)data[2] << 8) | data[3];
    detail = word & 7;
    summary = (word >> 16) & 1;
    reserved = word & 0x00020008u;
    if (detail & 1) strcat(labels, "OPEN_CIRCUIT");
    if (detail & 2) strcat(labels, labels[0] ? "|SHORT_TO_GND" : "SHORT_TO_GND");
    if (detail & 4) strcat(labels, labels[0] ? "|SHORT_TO_VCC" : "SHORT_TO_VCC");
    if (!labels[0]) strcpy(labels, "NONE");
    issue = reserved ? (summary != !!detail ? "RESERVED_BITS|FAULT_MISMATCH" : "RESERVED_BITS") :
                      (summary != !!detail ? "FAULT_MISMATCH" : "NONE");
    status = strcmp(issue, "NONE") ? "INVALID_FRAME" : detail ? "FAULT" : "OK";
    if (strcmp(status, "OK")) {
        /* Conservatively suppress cold-junction numbers too: this example
         * does not establish their validity in a faulty or malformed frame. */
        n = snprintf(output, capacity,
                     "MX_DISPLAY raw=%08" PRIx32 " status=%s faults=%s issue=%s "
                     "thermocouple_mC=INVALID ambient_mC=%s",
                     word, status, labels, issue,
                     !strcmp(status, "FAULT") ? "UNQUALIFIED" : "INVALID_FRAME");
    } else {
        tc = (word >> 18) & 0x3fff;
        ambient = (word >> 4) & 0xfff;
        if (tc & 0x2000) tc -= 0x4000;
        if (ambient & 0x800) ambient -= 0x1000;
        n = snprintf(output, capacity,
                     "MX_DISPLAY raw=%08" PRIx32 " status=OK faults=NONE issue=NONE "
                     "thermocouple_mC=%.4f ambient_mC=%.4f",
                     word, tc * 250.0, ambient * 62.5);
    }
    if (n < 0 || (size_t)n >= capacity)
        return -ENOSPC;
    return 0;
}
#endif
