/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef MAX31855_GUEST_PROTOCOL_H
#define MAX31855_GUEST_PROTOCOL_H
#include <linux/types.h>
#include <linux/ioctl.h>

#define MX_VERSION 1
#define MX_BYTES 4

/* Fixed-width ABI for the only userspace broker. No sensor values live here. */
struct mx_packet {
    __u32 version, id, length;
    __s32 status;
    __u8 data[MX_BYTES];
};
struct mx_state {
    __u32 started, completed, protocol_errors, busy;
    __s32 last_status;
};
#define MX_IOC_PROBE _IO('M', 1)
#define MX_IOC_STATE _IOR('M', 2, struct mx_state)
#endif
