#include <stdio.h>
#include "pico/stdlib.h"
#include "hardware/gpio.h"
#include "hardware/i2c.h"
#include "hardware/regs/i2c.h"
#include "hardware/sync.h"
#include "protocol_host.h"
#include "breakpoint_program.h"

static uint64_t hal_now(void *unused) { (void)unused; return time_us_64(); }
static void hal_delay(void *unused, uint32_t us) { (void)unused; busy_wait_us_32(us); }
static uint32_t hal_read(void *unused) { (void)unused; return gpio_get_all(); }
static void hal_write(void *unused, uint32_t mask, uint32_t value) {
    (void)unused; gpio_put_masked(mask, value);
}

static void initialize_pins(void) {
    const uint32_t outputs = 0x7ffu | PH_RESET | PH_TRIGGER;
    for (unsigned pin = 0; pin <= 22; ++pin) {
        gpio_init(pin);
        gpio_disable_pulls(pin);
    }
    /* Set reset low before turning on its output enable. */
    gpio_put_masked(outputs, 0);
    gpio_set_dir_out_masked(outputs);
    gpio_init(25);
    gpio_set_dir(25, GPIO_OUT);
    gpio_put(25, 0);

    /* One fixed write byte fits in the hardware RX FIFO without an ISR. */
    i2c_init(i2c1, 100000);
    gpio_set_function(26, GPIO_FUNC_I2C);
    gpio_set_function(27, GPIO_FUNC_I2C);
    gpio_disable_pulls(26);
    gpio_disable_pulls(27);
    i2c_set_slave_mode(i2c1, true, 0x42);
    i2c_get_hw(i2c1)->intr_mask = 0;
    (void)i2c_get_hw(i2c1)->clr_intr;
}

static bool collect_i2c_stop(uint8_t *payload, unsigned *length) {
    uint64_t deadline = time_us_64() + 5000;
    *length = 0;
    while (!(i2c_get_hw(i2c1)->raw_intr_stat & I2C_IC_RAW_INTR_STAT_STOP_DET_BITS)) {
        if (time_us_64() >= deadline) return false;
        tight_loop_contents();
    }
    if (i2c_get_hw(i2c1)->raw_intr_stat & I2C_IC_RAW_INTR_STAT_RX_OVER_BITS) return false;
    while (i2c_get_read_available(i2c1)) {
        *payload = i2c_read_byte_raw(i2c1);
        ++*length;
        if (*length > 16) return false;
    }
    (void)i2c_get_hw(i2c1)->clr_stop_det;
    return *length == 1 && *payload == 0xa5;
}

int main(void) {
    initialize_pins();
    stdio_init_all(); /* No wait for a USB connection. GPIO UART is disabled. */
    sleep_ms(100); /* The separately flashed STM32 fixture reaches idle first. */
    ph_host h;
    ph_init(&h, (ph_hal){NULL, hal_now, hal_delay, hal_read, hal_write});
    bool ok = ph_reset(&h) && ph_load(&h, breakpoint_program, BP_WORD_COUNT);
    uint8_t payload = 0;
    unsigned payload_length = 0;
    uint64_t start = time_us_64();
    uint32_t irq_state = save_and_disable_interrupts();
    if (ok) ok = ph_start(&h) && ph_prearm(&h) && ph_breakpoint_demo(&h);
    /* Independent physical STOP check, including the deliberately early PA1 build. */
    if (ok && !collect_i2c_stop(&payload, &payload_length)) ok = ph_abort(&h, PH_COMPLETION);
    uint64_t elapsed = time_us_64() - start;
    restore_interrupts(irq_state);
    gpio_put(25, ok && !h.application_mismatch);
    /* Logging is outside the armed transaction. There is no automatic retry. */
    for (;;) {
        printf("transport=%s error=%s app=%s phase=%08lx early_done=%u "
               "resumed=%u released=%u maybe_halted=%u id=%08lx device=%08lx "
               "i2c_bytes=%u payload=%02x elapsed_us=%llu commands=%lu waits=%lu\n",
               ok ? "ok" : "failed", ph_error_name(h.error),
               !h.application_checked ? "not_checked" :
                   h.application_mismatch ? "mismatch" : "pending_ok", (unsigned long)h.held_phase,
               h.completion_before_release, h.resumed, h.hold_released,
               h.target_may_be_halted, (unsigned long)h.idcode, (unsigned long)h.device_id,
               payload_length, payload, (unsigned long long)elapsed,
               (unsigned long)h.commands, (unsigned long)h.waits);
        sleep_ms(2000);
    }
}
