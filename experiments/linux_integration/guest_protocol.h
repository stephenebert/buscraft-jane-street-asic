/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef PROTOCOL_LINUX_GUEST_H
#define PROTOCOL_LINUX_GUEST_H
#include <linux/types.h>
#include <linux/ioctl.h>

#define LI_VERSION 1
#define LI_MAX_MSGS 4
#define LI_MAX_DATA 64
#define LI_OP_XFER 1
#define LI_OP_ARM 2
#define LI_OP_IRQ 3
#define LI_OP_FINISH 4

/* Fixed-width ABI between the fixture and its sole userspace broker. */
struct li_msg {
    __u16 addr, flags, len, reserved;
    __u8 data[LI_MAX_DATA];
};
struct li_summary {
    __u32 condition, notifications, event_ids, probe_ok;
    __u32 post_read_done, parent_irqs, shared_services, irq_level;
    __u32 fixture_xfers, masked, protocol_errors, reserved;
};
struct li_packet {
    __u32 version, id, op, count;
    __s32 status;
    __u32 irq, condition, reserved;
    struct li_msg msgs[LI_MAX_MSGS];
    struct li_summary summary;
};
struct li_state {
    __u32 parent_irqs, shared_services, irq_level, other_level;
    __u32 masked, xfers, protocol_errors, broker_busy;
};
#define LI_IOC_PROBE _IO('L', 1)
#define LI_IOC_ARM _IOW('L', 2, __u32)
#define LI_IOC_STATE _IOR('L', 3, struct li_state)
#define LI_IOC_QUERY _IOR('L', 4, __u32)
#define LI_IOC_FINISH _IOW('L', 5, struct li_summary)
#endif
