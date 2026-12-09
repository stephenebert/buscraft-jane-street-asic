#include "capture.h"

#include <inttypes.h>
#include <stdio.h>
#include "hardware/clocks.h"
#include "hardware/gpio.h"
#include "pico/stdlib.h"
#include "pico/stdio.h"

static volatile uint32_t samples[CAP_WORDS];
static cap_t capture;

static uint32_t crc32(const volatile uint32_t *words, uint32_t count) {
    uint32_t crc = UINT32_MAX;
    for (uint32_t n = 0; n < count; ++n) {
        uint32_t value = words[n];
        for (uint byte = 0; byte < 4; ++byte) {
            crc ^= (value >> (byte * 8u)) & 255u;
            for (uint bit = 0; bit < 8; ++bit)
                crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
        }
    }
    return ~crc;
}

int main(void) {
    if (!set_sys_clock_khz(CAP_SYS_HZ / 1000u, true)) return 1;
    stdio_init_all();
    gpio_init(2);
    gpio_set_dir(2, GPIO_IN);
    gpio_disable_pulls(2);
    if (!cap_init(&capture, samples, CAP_WORDS, 0, 2)) {
        puts("ERROR capture initialization");
        return 1;
    }
    /* No UART target is enabled by this image's build. USB only, after capture. */
    for (;;) {
        if (getchar_timeout_us(100000) != 'a') continue;
        if (gpio_get(0) == 0 || gpio_get(1) == 0 || !cap_arm(&capture)) {
            puts("ERROR require idle bus and low trigger before arming");
            continue;
        }
        puts("ARMED eeprom-capture-v1");
        stdio_flush();
        uint64_t armed_at = time_us_64(), started_at = 0;
        const char *status = "complete";
        for (;;) {
            uint64_t now = time_us_64();
            uint32_t available = cap_available_words(&capture);
            if (available && !started_at) started_at = now;
            if (cap_loss(&capture)) { status = "loss"; break; }
            if (cap_done(&capture)) break;
            if (!started_at && now - armed_at >= CAP_TRIGGER_TIMEOUT_US) {
                status = "trigger_timeout";
                break;
            }
            if (started_at && now - started_at >= CAPTURE_US + CAP_DRAIN_ALLOWANCE_US) {
                status = "capture_timeout";
                break;
            }
            tight_loop_contents();
        }
        cap_stop(&capture);
        uint32_t count = cap_available_words(&capture);
        uint32_t loss = cap_loss(&capture), crc = crc32(samples, count);
        /* Header followed by exactly bytes bytes, then a newline END marker.
         * Neither printf nor USB serialization runs in the sampling loop. */
        printf("{\"format\":\"eeprom-capture-v1\",\"status\":\"%s\","
               "\"complete\":%s,\"words\":%" PRIu32 ",\"samples\":%" PRIu32 ","
               "\"bytes\":%" PRIu32 ",\"crc32\":\"%08" PRIx32 "\","
               "\"loss_flags\":%" PRIu32 ",\"overflow\":%s,"
               "\"sys_hz\":%u,\"pio_divider\":3,\"instructions_per_sample\":2,"
               "\"sample_hz\":%u,\"sda_gpio\":0,\"scl_gpio\":1,"
               "\"trigger_gpio\":2,\"packing\":\"u32le-lsb-first-sda-bit0\","
               "\"clock_measured\":false}\n",
               status, cap_done(&capture) ? "true" : "false", count, count * 16u,
               count * 4u, crc, loss, (loss & CAP_LOSS_RXSTALL) ? "true" : "false",
               CAP_SYS_HZ, CAP_SAMPLE_HZ);
        stdio_put_string((const char *)samples, (int)(count * sizeof(uint32_t)), false, false);
        puts("\nEND eeprom-capture-v1");
        stdio_flush();
    }
}
