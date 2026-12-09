// SPDX-License-Identifier: GPL-2.0-only
/* Add the current MCP23017 output-only pin requirements to the unchanged
 * full-kernel guest. Link with --wrap=ioctl. All ordinary requests still use
 * the real kernel ioctl; this does not emulate GPIO or select an outcome. */
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <linux/gpio.h>

int __real_ioctl(int fd, unsigned long request, ...);
static int reserved_fd = -1;

int __wrap_ioctl(int fd, unsigned long request, ...)
{
    void *argument = NULL;
    if (_IOC_DIR(request) != _IOC_NONE) {
        va_list args;
        va_start(args, request);
        argument = va_arg(args, void *);
        va_end(args);
    }
    if (request == GPIO_GET_LINEEVENT_IOCTL && reserved_fd < 0) {
        struct gpiohandle_request outputs = {0};
        outputs.lineoffsets[0] = 7;
        outputs.lineoffsets[1] = 15;
        outputs.flags = GPIOHANDLE_REQUEST_OUTPUT;
        outputs.lines = 2;
        strcpy(outputs.consumer_label, "physical-output-only-pins");
        if (__real_ioctl(fd, GPIO_GET_LINEHANDLE_IOCTL, &outputs)) {
            perror("reserve MCP23017 output-only pins");
            exit(2);
        }
        reserved_fd = outputs.fd; /* Retain ownership until disposable guest powers off. */
        printf("PHYSICAL_PROFILE GPIO7=output-low GPIO15=output-low fd=%d\n", reserved_fd);
    }
    return __real_ioctl(fd, request, argument);
}
