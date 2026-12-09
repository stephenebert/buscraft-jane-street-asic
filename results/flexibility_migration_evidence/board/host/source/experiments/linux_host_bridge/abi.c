/* SPDX-License-Identifier: GPL-2.0-only */
#include <stdio.h>
#include <stddef.h>
#include <linux/gpio.h>
#include "bridge_protocol.h"
int main(void) {
    printf("{\"status\":%zu,\"trigger\":%zu,\"chip_info\":%zu,\"handle_request\":%zu,\"event_request\":%zu,\"event_data\":%zu,\"prepare\":%lu,\"trigger_ioctl\":%lu,\"chip_ioctl\":%lu,\"handle_ioctl\":%lu,\"event_ioctl\":%lu}\n",
           sizeof(struct ttb_status), sizeof(struct ttb_trigger),
           sizeof(struct gpiochip_info), sizeof(struct gpiohandle_request),
           sizeof(struct gpioevent_request), sizeof(struct gpioevent_data),
           (unsigned long)TTB_PREPARE, (unsigned long)TTB_TRIGGER,
           (unsigned long)GPIO_GET_CHIPINFO_IOCTL,
           (unsigned long)GPIO_GET_LINEHANDLE_IOCTL,
           (unsigned long)GPIO_GET_LINEEVENT_IOCTL);
}
