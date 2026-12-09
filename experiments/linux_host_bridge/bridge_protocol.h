/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef TT_LINUX_BRIDGE_PROTOCOL_H
#define TT_LINUX_BRIDGE_PROTOCOL_H
#include <linux/types.h>
#include <linux/ioctl.h>
#define TTB_VERSION 1
struct ttb_trigger { __u64 generation; __u64 deadline_ns; };
struct ttb_status {
    __u32 version, prepared;
    __u64 generation, triggered_ns, serviced_ns;
    __u32 parent_irqs, other_services, other_pending, parent_active;
};
#define TTB_PREPARE _IOR('T', 0x51, struct ttb_status)
#define TTB_TRIGGER _IOW('T', 0x52, struct ttb_trigger)
#define TTB_STATUS _IOR('T', 0x53, struct ttb_status)
#define TTB_CANCEL _IO('T', 0x54)
#endif
