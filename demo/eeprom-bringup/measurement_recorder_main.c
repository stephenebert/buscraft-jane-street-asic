#include "measurement_capture.h"
#include <stdio.h>
#include "hardware/clocks.h"
#include "hardware/gpio.h"
#include "pico/stdlib.h"
#include "pico/stdio_usb.h"

static volatile uint32_t samples[MEASUREMENT_RECORDER_WORDS];
static measurement_capture capture;

int main(void) {
    if (!set_sys_clock_khz(MEASUREMENT_SYS_HZ / 1000u, true)) return 1;
    stdio_init_all();
    if (!measurement_init(&capture, samples, MEASUREMENT_RECORDER8)) return 1;
    for (;;) {
        while (!stdio_usb_connected()) sleep_ms(10);
        /* The collector queries only after opening/purging every serial port.
         * Ignore premature arm characters; a query never starts acquisition. */
        bool queried = false;
        while (stdio_usb_connected() && !queried)
            queried = getchar_timeout_us(100000) == '?';
        if (!queried) continue;
        measurement_banner(&capture);
        while (stdio_usb_connected()) {
            if (getchar_timeout_us(100000) != 'a') continue;
            if (!gpio_get(0) || !gpio_get(1) || !measurement_arm(&capture)) {
                puts("ERROR require idle bus and low trigger");
                continue;
            }
            puts("ARMED eeprom-measurement-v1");
            stdio_flush();
            const char *status = measurement_wait(&capture);
            measurement_stop(&capture);
            measurement_export(&capture, status);
        }
    }
}
