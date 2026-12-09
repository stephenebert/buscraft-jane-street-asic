#include "measurement_capture.h"
#include <stdio.h>
#include "hardware/clocks.h"
#include "hardware/gpio.h"
#include "hardware/sync.h"
#include "pico/stdlib.h"
#include "pico/stdio_usb.h"

/* Data GP0..7, request8, command9/10, reset20 and trigger21. No GP28 output. */
#define HOST_OUTPUTS (((1u << 11) - 1u) | (1u << 20) | (1u << 21))
static volatile uint32_t samples[MEASUREMENT_PROBE_WORDS];
static measurement_capture capture;

int main(void) {
    gpio_init(20);
    gpio_put(20, false);
    gpio_set_dir(20, GPIO_OUT);
    for (uint pin = 0; pin < 28; ++pin) {
        if (pin != 20 && (HOST_OUTPUTS & (1u << pin))) {
            gpio_init(pin);
            gpio_put(pin, false);
            gpio_set_dir(pin, GPIO_OUT);
        }
    }
    if (!set_sys_clock_khz(MEASUREMENT_SYS_HZ / 1000u, true)) return 1;
    stdio_init_all();
    if (!measurement_init(&capture, samples, MEASUREMENT_HOST_PROBE)) return 1;
    for (;;) {
        while (!stdio_usb_connected()) sleep_ms(10);
        /* Query after serial-open purge; reset and all host outputs stay low.
         * In particular, an 'a' received before '?' cannot release reset. */
        bool queried = false;
        while (stdio_usb_connected() && !queried)
            queried = getchar_timeout_us(100000) == '?';
        if (!queried) continue;
        measurement_banner(&capture);
        while (stdio_usb_connected()) {
            if (getchar_timeout_us(100000) != 'a') continue;
            gpio_put_masked(HOST_OUTPUTS, 0);
            sleep_ms(1); /* Hold reset before arming; no loader transactions. */
            if (!measurement_arm(&capture)) {
                puts("ERROR capture arm while reset asserted");
                continue;
            }
            puts("ARMED eeprom-measurement-v1");
            stdio_flush();
            uint32_t interrupts = save_and_disable_interrupts();
            gpio_put(20, true);
            const char *status = measurement_wait(&capture);
            gpio_put_masked(HOST_OUTPUTS, 0); /* Reset and every host output low. */
            measurement_stop(&capture);
            restore_interrupts(interrupts);
            measurement_export(&capture, status);
        }
    }
}
