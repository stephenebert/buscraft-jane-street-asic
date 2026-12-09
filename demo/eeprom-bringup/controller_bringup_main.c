// SPDX-License-Identifier: Apache-2.0
// Derived from the project one-shot controller; only startup adds a nonarming
// identity query after USB opens. Transaction body and cleanup are unchanged.
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

#include "hardware/clocks.h"
#include "hardware/gpio.h"
#include "hardware/i2c.h"
#include "hardware/regs/i2c.h"
#include "hardware/sync.h"
#include "pico/stdlib.h"
#include "pico/stdio_usb.h"

#ifndef EEPROM_CONTROLLER_RETRY
#define EEPROM_CONTROLLER_RETRY 0
#endif
#if EEPROM_CONTROLLER_RETRY != 0 && EEPROM_CONTROLLER_RETRY != 1
#error "EEPROM_CONTROLLER_RETRY must be 0 or 1"
#endif

enum {
    TRIGGER_PIN = 2,
    DONE_PIN = 3,
    SDA_PIN = 4,
    SCL_PIN = 5,
    BUS_HZ = 100000,
    SYSTEM_KHZ = 120000,
    ADDRESS = 0x50,
    OFFSET = 0x03,
    VALUE = 0xca,
    INITIAL_BYTE = 0x35,
    IO_BUDGET_US = 9000,
    CASE_BUDGET_US = 10000,
    INTER_TRANSFER_GAP_US = 100,
    RETRY_DELAY_US = 5000,
    TRIGGER_WINDOW_US = 30000000,
};

typedef struct {
    bool pointer_called;
    bool read_called;
    int pointer_ret;
    int read_ret;
    uint8_t byte;
    uint64_t pointer_begin_us;
    uint64_t pointer_end_us;
    uint64_t read_begin_us;
    uint64_t read_end_us;
    bool read_stop_seen;
} read_attempt;

typedef struct {
    bool trigger_seen;
    bool program_called;
    int program_ret;
    uint64_t trigger_wait_us;
    uint64_t start_us;
    uint64_t program_begin_us;
    uint64_t program_end_us;
    uint64_t program_to_read_gap_us;
    uint64_t retry_wait_us;
    uint64_t release_elapsed_us;
    uint64_t done_elapsed_us;
    uint32_t released_levels;
    unsigned attempts;
    const char *terminal_phase;
    read_attempt read[2];
} case_result;

static void release_bus_pads(void) {
    // Set the SIO OE bits before switching from peripheral ownership to SIO.
    // This releases our pads even if the peripheral is stuck stretching SCL.
    gpio_set_dir(SDA_PIN, GPIO_IN);
    gpio_set_dir(SCL_PIN, GPIO_IN);
    gpio_set_function(SDA_PIN, GPIO_FUNC_SIO);
    gpio_set_function(SCL_PIN, GPIO_FUNC_SIO);
    gpio_disable_pulls(SDA_PIN);
    gpio_disable_pulls(SCL_PIN);
    i2c_deinit(i2c0); // Asserts reset; does not wait for a bus transaction.
}

static void initialize_safe_pins(void) {
    gpio_init(TRIGGER_PIN);
    gpio_set_dir(TRIGGER_PIN, GPIO_IN);
    gpio_pull_down(TRIGGER_PIN);
    gpio_init(DONE_PIN);
    gpio_put(DONE_PIN, 0);
    gpio_set_dir(DONE_PIN, GPIO_OUT);
    gpio_init(SDA_PIN);
    gpio_init(SCL_PIN);
    release_bus_pads();
}

static bool before(uint64_t deadline_us) {
    return time_us_64() < deadline_us;
}

static bool wait_read_stop(uint64_t deadline_us) {
    // SDK read completion means RX data is available, not that STOP finished.
    for (;;) {
        if (i2c_get_hw(i2c0)->raw_intr_stat & I2C_IC_RAW_INTR_STAT_STOP_DET_BITS) {
            (void)i2c_get_hw(i2c0)->clr_stop_det;
            return true;
        }
        if (!before(deadline_us)) return false;
        tight_loop_contents();
    }
}

static bool random_read(case_result *r, read_attempt *a, uint64_t deadline_us) {
    const uint8_t offset = OFFSET;
    if (!before(deadline_us)) {
        r->terminal_phase = "before_pointer_deadline";
        return false;
    }
    (void)i2c_get_hw(i2c0)->clr_stop_det;
    a->pointer_called = true;
    a->pointer_begin_us = time_us_64() - r->start_us;
    a->pointer_ret = i2c_write_blocking_until(i2c0, ADDRESS, &offset, 1, true,
                                            from_us_since_boot(deadline_us));
    a->pointer_end_us = time_us_64() - r->start_us;
    if (a->pointer_ret != 1) {
        r->terminal_phase = "pointer_write_failed";
        return false; // Never continue a failed no-STOP write with a read.
    }
    if (!before(deadline_us)) {
        r->terminal_phase = "before_read_deadline";
        return false;
    }
    // The SDK read helper has a TX-space loop without a timeout. In this
    // single-byte, single-core, IRQ-disabled path nobody else feeds the FIFO.
    // A completed pointer write has drained it; check that invariant first.
    if (!i2c_get_write_available(i2c0)) {
        r->terminal_phase = "read_fifo_not_available";
        return false;
    }
    a->read_called = true;
    a->read_begin_us = time_us_64() - r->start_us;
    a->read_ret = i2c_read_blocking_until(i2c0, ADDRESS, &a->byte, 1, false,
                                         from_us_since_boot(deadline_us));
    a->read_end_us = time_us_64() - r->start_us;
    if (a->read_ret == PICO_ERROR_TIMEOUT) {
        r->terminal_phase = "read_timeout";
        return false; // Timeout does not establish a STOP; release pads below.
    }
    a->read_stop_seen = wait_read_stop(deadline_us);
    if (!a->read_stop_seen) {
        r->terminal_phase = "read_stop_deadline";
        return false;
    }
    if (a->read_ret != 1) {
        r->terminal_phase = "read_failed";
        return false;
    }
    r->terminal_phase = a->byte == VALUE ? "read_value_matches" : "read_value_mismatch";
    return true;
}

static void run_case(case_result *r) {
    const uint8_t program[] = {OFFSET, VALUE};
    const uint64_t deadline_us = r->start_us + IO_BUDGET_US;
    r->terminal_phase = "bus_not_idle";
    if (!gpio_get(SDA_PIN) || !gpio_get(SCL_PIN)) return;

    r->program_called = true;
    r->program_begin_us = time_us_64() - r->start_us;
    r->program_ret = i2c_write_blocking_until(i2c0, ADDRESS, program, sizeof program,
                                            false, from_us_since_boot(deadline_us));
    r->program_end_us = time_us_64() - r->start_us;
    if (r->program_ret != (int)sizeof program) {
        r->terminal_phase = "program_write_failed";
        return;
    }

    // Explicit smoke-fixture guard: the host must finish the 58-word frontend's
    // STOP handling and re-arm it before the next transaction. This is not a
    // delay inserted into the historical driver helpers.
    const uint64_t gap_start_us = time_us_64();
    if (gap_start_us + INTER_TRANSFER_GAP_US >= deadline_us) {
        r->terminal_phase = "program_to_read_gap_does_not_fit_deadline";
        return;
    }
    busy_wait_until(from_us_since_boot(gap_start_us + INTER_TRANSFER_GAP_US));
    r->program_to_read_gap_us = time_us_64() - gap_start_us;

    r->attempts = 1;
    if (random_read(r, &r->read[0], deadline_us)) return;
#if EEPROM_CONTROLLER_RETRY
    // This is the only retry. A generic SDK pointer-write error is compatible
    // with address NACK, but not proof of EEPROM busy: preserve its real code.
    // SDK write errors other than TIMEOUT already wait for hardware abort STOP.
    if (!r->read[0].pointer_called || r->read[0].pointer_ret != PICO_ERROR_GENERIC)
        return;
    const uint64_t wait_start_us = time_us_64();
    if (wait_start_us + RETRY_DELAY_US >= deadline_us) {
        r->terminal_phase = "retry_does_not_fit_deadline";
        return;
    }
    busy_wait_until(from_us_since_boot(wait_start_us + RETRY_DELAY_US));
    r->retry_wait_us = time_us_64() - wait_start_us;
    if (!gpio_get(SDA_PIN) || !gpio_get(SCL_PIN) ||
        (i2c_get_hw(i2c0)->status & I2C_IC_STATUS_MST_ACTIVITY_BITS)) {
        r->terminal_phase = "retry_bus_not_idle";
        return;
    }
    // SDK stores nostop into this flag even after an abort that emitted STOP.
    // The explicit retry is a new transaction, so discard that stale flag.
    i2c0->restart_on_next = false;
    r->attempts = 2;
    (void)random_read(r, &r->read[1], deadline_us);
#endif
}

static bool wait_trigger(uint64_t armed_us) {
    bool saw_low = !gpio_get(TRIGGER_PIN);
    while (before(armed_us + TRIGGER_WINDOW_US)) {
        const bool high = gpio_get(TRIGGER_PIN);
        if (!high) saw_low = true;
        else if (saw_low) return true;
        tight_loop_contents();
    }
    return false;
}

static void print_attempt(const read_attempt *a) {
    printf("{\"pointer_called\":%u,\"pointer_ret\":%d,"
           "\"pointer_begin_us\":%" PRIu64 ",\"pointer_end_us\":%" PRIu64 ","
           "\"read_called\":%u,\"read_ret\":%d,"
           "\"read_begin_us\":%" PRIu64 ",\"read_end_us\":%" PRIu64 ","
           "\"byte\":%u,\"read_stop_seen\":%u}",
           (unsigned)a->pointer_called, a->pointer_ret, a->pointer_begin_us,
           a->pointer_end_us, (unsigned)a->read_called, a->read_ret,
           a->read_begin_us, a->read_end_us, (unsigned)a->byte,
           (unsigned)a->read_stop_seen);
}

int main(void) {
    initialize_safe_pins();
    set_sys_clock_khz(SYSTEM_KHZ, true);
    stdio_init_all();
    while (!stdio_usb_connected()) sleep_ms(10); // Unarmed; no bus traffic.
    if (clock_get_hz(clk_sys) != SYSTEM_KHZ * 1000u) {
        printf("controller_error=unexpected_system_clock\n");
        for (;;) sleep_ms(1000);
    }
    while (getchar_timeout_us(100000)!='?') tight_loop_contents();
    printf("EEPROM_CONTROLLER_SMOKE retry=%u clk_sys=%lu bus_hz=%u "
           "addr=0x50 offset=0x03 value=0xca trigger=GP2 done=GP3 "
           "sda=GP4 scl=GP5 trigger_window_us=%u io_budget_us=%u "
           "case_budget_us=%u inter_transfer_gap_us=%u retry_delay_us=%u\n"
           "ARM: send literal a\n",
           (unsigned)EEPROM_CONTROLLER_RETRY,
           (unsigned long)clock_get_hz(clk_sys), BUS_HZ, TRIGGER_WINDOW_US,
           IO_BUDGET_US, CASE_BUDGET_US, INTER_TRANSFER_GAP_US, RETRY_DELAY_US);
    while (getchar_timeout_us(100000) != 'a') { }

    const uint actual_baud = i2c_init(i2c0, BUS_HZ);
    gpio_set_function(SDA_PIN, GPIO_FUNC_I2C);
    gpio_set_function(SCL_PIN, GPIO_FUNC_I2C);
    gpio_disable_pulls(SDA_PIN);
    gpio_disable_pulls(SCL_PIN);
    case_result r = {.terminal_phase = "trigger_timeout"};
    r.read[0].byte = INITIAL_BYTE;
    r.read[1].byte = INITIAL_BYTE;
    printf("READY controller_smoke retry=%u actual_baud=%u; "
           "GP2 must be observed LOW then HIGH within 30 seconds\n",
           (unsigned)EEPROM_CONTROLLER_RETRY, actual_baud);
    stdio_flush();

    // Core1 is never launched. No USB/logging, alarm sleep, or network calls
    // occur from here through DONE. The hardware microsecond timer still runs.
    const uint32_t irq_state = save_and_disable_interrupts();
    const uint64_t armed_us = time_us_64();
    r.trigger_seen = wait_trigger(armed_us);
    r.start_us = time_us_64();
    r.trigger_wait_us = r.start_us - armed_us;
    if (r.trigger_seen) run_case(&r);
    release_bus_pads();
    r.release_elapsed_us = time_us_64() - r.start_us;
    r.released_levels = (gpio_get_all() >> SDA_PIN) & 3u;
    gpio_put(DONE_PIN, 1); // Completion, including failure; not a success flag.
    r.done_elapsed_us = time_us_64() - r.start_us;
    restore_interrupts(irq_state);

    printf("{\"experiment\":\"rp2040_eeprom_smoke\",\"retry_enabled\":%u,"
           "\"trigger_seen\":%u,\"trigger_wait_us\":%" PRIu64 ","
           "\"case_start_us\":%" PRIu64 ",\"program_called\":%u,"
           "\"program_ret\":%d,\"program_begin_us\":%" PRIu64 ","
           "\"program_end_us\":%" PRIu64 ","
           "\"program_to_read_gap_us\":%" PRIu64 ",\"attempts\":%u,"
           "\"retry_wait_us\":%" PRIu64 ",\"release_elapsed_us\":%" PRIu64 ","
           "\"done_elapsed_us\":%" PRIu64 ",\"case_budget_ok\":%u,"
           "\"released_levels_sda_bit0_scl_bit1\":%lu,"
           "\"terminal_phase\":\"%s\",\"read_attempts\":[",
           (unsigned)EEPROM_CONTROLLER_RETRY, (unsigned)r.trigger_seen,
           r.trigger_wait_us, r.start_us, (unsigned)r.program_called,
           r.program_ret, r.program_begin_us, r.program_end_us,
           r.program_to_read_gap_us, r.attempts,
           r.retry_wait_us, r.release_elapsed_us, r.done_elapsed_us,
           (unsigned)(r.trigger_seen && r.done_elapsed_us <= CASE_BUDGET_US),
           (unsigned long)r.released_levels, r.terminal_phase);
    print_attempt(&r.read[0]);
    printf(",");
    print_attempt(&r.read[1]);
    printf("]}\n");
    stdio_flush();
    for (;;) sleep_ms(1000); // One shot only; reset/re-arm for another trial.
}
