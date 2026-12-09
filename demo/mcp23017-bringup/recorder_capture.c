#include "recorder_capture.h"
#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#include "hardware/clocks.h"
#include "hardware/dma.h"
#include "hardware/gpio.h"
#include "hardware/regs/dma.h"
#include "hardware/regs/pio.h"
#include "hardware/structs/sio.h"
#include "hardware/sync.h"
#include "pico/stdio.h"
#include "pico/time.h"
#include "recorder_capture.pio.h"

static bool stop_dma(measurement_capture *c) {
    dma_hw->abort = 1u << (uint)c->dma;
    uint64_t deadline = time_us_64() + 100u;
    while (dma_channel_is_busy((uint)c->dma)) {
        if (time_us_64() >= deadline) {
            c->loss |= MEASUREMENT_DMA_ERROR;
            return false;
        }
        tight_loop_contents();
    }
    return true;
}

bool measurement_init(measurement_capture *c, volatile uint32_t *buffer, measurement_profile profile) {
    if (!c || !buffer || ((uintptr_t)buffer & 3u) || clock_get_hz(clk_sys) != MEASUREMENT_SYS_HZ ||
        (profile != MEASUREMENT_RECORDER8 && profile != MEASUREMENT_HOST_PROBE)) return false;
    memset(c, 0, sizeof(*c));
    c->profile = profile;
    bool wide = profile == MEASUREMENT_RECORDER8;
    c->word_count = wide ? MEASUREMENT_RECORDER_WORDS : MEASUREMENT_PROBE_WORDS;
    c->bits = wide ? 8u : 1u;
    c->base_gpio = wide ? 0u : 28u;
    c->trigger_gpio = wide ? 2u : 20u;
    c->divider = wide ? 6u : 3u;
    c->sample_hz = MEASUREMENT_SYS_HZ / (c->divider * 2u);
    c->sample_count = c->word_count * (32u / c->bits);
    c->words = buffer;
    c->pio = pio0;
    c->dma = -1;
    int sm = pio_claim_unused_sm(c->pio, false);
    if (sm < 0) return false;
    c->sm = (uint)sm;
    c->dma = dma_claim_unused_channel(false);
    if (c->dma < 0 || !pio_can_add_program(c->pio, &mcp23017_measurement_program)) {
        if (c->dma >= 0) dma_channel_unclaim((uint)c->dma);
        pio_sm_unclaim(c->pio, c->sm);
        return false;
    }
    dma_channel_set_irq0_enabled((uint)c->dma, false);
    dma_channel_set_irq1_enabled((uint)c->dma, false);
    uint16_t instructions[mcp23017_measurement_program.length];
    memcpy(instructions, mcp23017_measurement_program.instructions, sizeof(instructions));
    instructions[0] = pio_encode_wait_gpio(true, c->trigger_gpio);
    instructions[1] = pio_encode_in(pio_pins, c->bits);
    struct pio_program program = mcp23017_measurement_program;
    program.instructions = instructions;
    c->offset = pio_add_program(c->pio, &program);
    uint32_t mask = 0;
    for (uint pin = c->base_gpio; pin < c->base_gpio + c->bits; ++pin) {
        gpio_init(pin);
        gpio_set_dir(pin, GPIO_IN);
        gpio_disable_pulls(pin);
        mask |= 1u << pin;
    }
    pio_set_input_sync_bypass_with_mask(c->pio, 0, mask | (1u << c->trigger_gpio));
    pio_sm_config config = mcp23017_measurement_program_get_default_config(c->offset);
    sm_config_set_in_pins(&config, c->base_gpio);
    sm_config_set_in_shift(&config, true, true, 32);
    sm_config_set_clkdiv_int_frac(&config, (uint16_t)c->divider, 0);
    sm_config_set_fifo_join(&config, PIO_FIFO_JOIN_NONE);
    if (pio_sm_init(c->pio, c->sm, c->offset, &config) != PICO_OK) return false;
    c->initialized = true;
    return true;
}

bool measurement_arm(measurement_capture *c) {
    if (!c || !c->initialized || c->armed || gpio_get(c->trigger_gpio) ||
        clock_get_hz(clk_sys) != MEASUREMENT_SYS_HZ) return false;
    pio_sm_set_enabled(c->pio, c->sm, false);
    if (!stop_dma(c)) return false;
    pio_interrupt_clear(c->pio, c->sm);
    pio_sm_restart(c->pio, c->sm);
    pio_sm_clkdiv_restart(c->pio, c->sm);
    hw_clear_bits(&c->pio->sm[c->sm].shiftctrl, PIO_SM0_SHIFTCTRL_FJOIN_RX_BITS);
    pio_sm_clear_fifos(c->pio, c->sm);
    pio_sm_put(c->pio, c->sm, c->sample_count - 1u);
    pio_sm_exec(c->pio, c->sm, pio_encode_pull(false, true));
    pio_sm_exec(c->pio, c->sm, pio_encode_mov(pio_x, pio_osr));
    hw_set_bits(&c->pio->sm[c->sm].shiftctrl, PIO_SM0_SHIFTCTRL_FJOIN_RX_BITS);
    pio_sm_exec(c->pio, c->sm, pio_encode_jmp(c->offset));
    c->pio->fdebug = 1u << (PIO_FDEBUG_RXSTALL_LSB + c->sm);
    dma_channel_hw_addr((uint)c->dma)->ctrl_trig =
        DMA_CH0_CTRL_TRIG_READ_ERROR_BITS | DMA_CH0_CTRL_TRIG_WRITE_ERROR_BITS;
    dma_channel_config config = dma_channel_get_default_config((uint)c->dma);
    channel_config_set_transfer_data_size(&config, DMA_SIZE_32);
    channel_config_set_read_increment(&config, false);
    channel_config_set_write_increment(&config, true);
    channel_config_set_dreq(&config, pio_get_dreq(c->pio, c->sm, false));
    channel_config_set_high_priority(&config, true);
    c->available = c->loss = 0;
    c->complete = false;
    dma_channel_configure((uint)c->dma, &config, c->words, &c->pio->rxf[c->sm], c->word_count, true);
    c->armed = true;
    pio_sm_set_enabled(c->pio, c->sm, true);
    return true;
}

uint32_t measurement_loss(measurement_capture *c) {
    if (!c || !c->initialized) return MEASUREMENT_PROGRESS_ERROR;
    if (c->pio->fdebug & (1u << (PIO_FDEBUG_RXSTALL_LSB + c->sm))) c->loss |= MEASUREMENT_RXSTALL;
    if (dma_channel_hw_addr((uint)c->dma)->ctrl_trig & DMA_CH0_CTRL_TRIG_AHB_ERROR_BITS)
        c->loss |= MEASUREMENT_DMA_ERROR;
    if (clock_get_hz(clk_sys) != MEASUREMENT_SYS_HZ) c->loss |= MEASUREMENT_CLOCK_ERROR;
    return c->loss;
}

uint32_t measurement_available(measurement_capture *c) {
    if (!c || !c->initialized) return 0;
    if (!c->armed) return c->available;
    dma_channel_hw_t *hw = dma_channel_hw_addr((uint)c->dma);
    uint32_t remaining = hw->transfer_count;
    uintptr_t next = hw->write_addr, base = (uintptr_t)c->words;
    __dmb();
    __compiler_memory_barrier();
    if (remaining > c->word_count || next < base || next - base > c->word_count * 4u ||
        (next - base) % 4u) {
        c->loss |= MEASUREMENT_PROGRESS_ERROR;
        return c->available;
    }
    /* Both registers advance after completed DMA writes. Taking the minimum
     * handles an intervening write without ever exposing a partial word. */
    uint32_t count = c->word_count - remaining, address = (uint32_t)((next - base) / 4u);
    uint32_t safe = count < address ? count : address;
    if (safe < c->available) c->loss |= MEASUREMENT_PROGRESS_ERROR;
    else c->available = safe;
    return c->available;
}

bool measurement_done(measurement_capture *c) {
    if (!c || !c->initialized) return false;
    if (c->armed && pio_interrupt_get(c->pio, c->sm) && !dma_channel_is_busy((uint)c->dma) &&
        measurement_available(c) == c->word_count && !measurement_loss(c)) c->complete = true;
    return c->complete && !measurement_loss(c);
}

void measurement_stop(measurement_capture *c) {
    if (!c || !c->initialized || !c->armed) return;
    (void)measurement_done(c);
    pio_sm_set_enabled(c->pio, c->sm, false);
    (void)measurement_available(c);
    (void)measurement_loss(c);
    (void)stop_dma(c);
    __dmb();
    c->armed = false;
}

uint8_t measurement_sample(const measurement_capture *c, uint32_t index) {
    uint32_t per_word = 32u / c->bits;
    return (uint8_t)((c->words[index / per_word] >> ((index % per_word) * c->bits)) &
                     ((1u << c->bits) - 1u));
}

const char *measurement_wait(measurement_capture *c) {
    uint64_t armed_at = time_us_64(), started_at = 0;
    uint32_t duration_us = c->sample_count / (c->sample_hz / 1000000u);
    for (;;) {
        uint64_t now = time_us_64();
        if ((gpio_get(c->trigger_gpio) || measurement_available(c)) && !started_at) started_at = now;
        if (measurement_loss(c)) return "loss";
        if (measurement_done(c)) return "complete";
        if (!started_at && now - armed_at >= 30000000u) return "trigger_timeout";
        if (started_at && now - started_at >= duration_us + 1000u) return "capture_timeout";
        tight_loop_contents();
    }
}

static const char *profile_name(const measurement_capture *c) {
    return c->profile == MEASUREMENT_RECORDER8 ? "recorder8" : "host-probe";
}

void measurement_banner(const measurement_capture *c) {
    printf("MCP23017_MEASUREMENT_PREPARATION profile=%s sample_hz=%" PRIu32
           " sample_bits=%" PRIu32 " sample_base_gpio=%" PRIu32 " trigger_gpio=%" PRIu32
           " words=%" PRIu32 "\n", profile_name(c), c->sample_hz, c->bits,
           c->base_gpio, c->trigger_gpio, c->word_count);
    stdio_flush();
}

void measurement_export(measurement_capture *c, const char *status) {
    uint32_t count = measurement_available(c), crc = UINT32_MAX;
    uint32_t cleanup_levels = gpio_get_all(), cleanup_oe = sio_hw->gpio_oe;
    for (uint32_t n = 0; n < count; ++n) {
        uint32_t value = c->words[n];
        for (uint byte = 0; byte < 4; ++byte) {
            crc ^= (value >> (byte * 8u)) & 255u;
            for (uint bit = 0; bit < 8; ++bit)
                crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
        }
    }
    crc = ~crc;
    uint32_t samples = count * (32u / c->bits), probe_bit = c->bits == 8u ? 3u : 0u;
    uint32_t previous = 0, last_rise = 0, periods = 0, sum = 0, minimum = UINT32_MAX, maximum = 0;
    bool have_rise = false;
    for (uint32_t i = 0; i < samples; ++i) {
        uint32_t value = (measurement_sample(c, i) >> probe_bit) & 1u;
        if (i && value && !previous) {
            if (have_rise) {
                uint32_t period = i - last_rise;
                ++periods; sum += period;
                if (period < minimum) minimum = period;
                if (period > maximum) maximum = period;
            }
            have_rise = true; last_rise = i;
        }
        previous = value;
    }
    uint32_t loss = measurement_loss(c);
    printf("{\"format\":\"mcp23017-measurement-v1\",\"profile\":\"%s\",\"status\":\"%s\","
           "\"channel_order\":[\"sda\",\"scl\",\"trigger\",\"probe\",\"done\",\"irq_n\",\"policy\",\"reset_n\"],"
           "\"complete\":%s,\"words\":%" PRIu32 ",\"samples\":%" PRIu32 ",\"bytes\":%" PRIu32 ","
           "\"crc32\":\"%08" PRIx32 "\",\"loss_flags\":%" PRIu32 ",\"overflow\":%s,"
           "\"sys_hz\":%u,\"pio_divider\":%" PRIu32 ",\"instructions_per_sample\":2,"
           "\"sample_hz\":%" PRIu32 ",\"sample_bits\":%" PRIu32 ",\"sample_base_gpio\":%" PRIu32 ","
           "\"trigger_gpio\":%" PRIu32 ",\"packing\":\"u32le-lsb-first\",\"clock_measured\":false,"
           "\"trigger_edge_recorded\":false,\"input_sync_stages\":2,\"nominal_duration_us\":%" PRIu32 ","
           "\"cleanup_gpio_levels\":%" PRIu32 ",\"cleanup_gpio_oe\":%" PRIu32 ","
           "\"probe_ratio\":{\"period_count\":%" PRIu32 ",\"period_sum_samples\":%" PRIu32 ","
           "\"min_period_samples\":%" PRIu32 ",\"max_period_samples\":%" PRIu32 ","
           "\"nominal_hz_numerator\":%" PRIu64 ",\"nominal_hz_denominator\":%" PRIu32 "}}\n",
           profile_name(c), status, measurement_done(c) ? "true" : "false", count, samples, count * 4u,
           crc, loss, (loss & MEASUREMENT_RXSTALL) ? "true" : "false", MEASUREMENT_SYS_HZ, c->divider,
           c->sample_hz, c->bits, c->base_gpio, c->trigger_gpio,
           c->sample_count / (c->sample_hz / 1000000u), cleanup_levels, cleanup_oe,
           periods, sum, periods ? minimum : 0u, maximum, (uint64_t)c->sample_hz * periods, sum);
    stdio_put_string((const char *)c->words, (int)(count * 4u), false, false);
    puts("\nEND mcp23017-measurement-v1");
    stdio_flush();
}
