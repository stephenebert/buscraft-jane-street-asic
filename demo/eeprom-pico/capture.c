#include "capture.h"

#include <string.h>
#include "hardware/clocks.h"
#include "hardware/dma.h"
#include "hardware/gpio.h"
#include "hardware/regs/dma.h"
#include "hardware/regs/pio.h"
#include "hardware/sync.h"
#include "pico/time.h"
#include "capture.pio.h"

static bool stop_dma(cap_t *c) {
    /* Same BUSY criterion as the SDK's E13-aware abort, with a finite guard. */
    dma_hw->abort = 1u << (uint)c->dma;
    uint64_t deadline = time_us_64() + 100u;
    while (dma_channel_is_busy((uint)c->dma)) {
        if (time_us_64() >= deadline) {
            c->loss |= CAP_LOSS_DMA;
            return false;
        }
        tight_loop_contents();
    }
    return true;
}

bool cap_init(cap_t *c, volatile uint32_t *buffer, uint32_t count,
              uint bus_base, uint trigger_gpio) {
    if (!c || !buffer || ((uintptr_t)buffer & 3u) || count != CAP_WORDS ||
        bus_base > 28u || trigger_gpio > 29u ||
        trigger_gpio == bus_base || trigger_gpio == bus_base + 1u ||
        clock_get_hz(clk_sys) != CAP_SYS_HZ) return false;
    memset(c, 0, sizeof(*c));
    c->pio = pio0;
    c->dma = -1;
    int sm = pio_claim_unused_sm(c->pio, false);
    if (sm < 0) return false;
    c->sm = (uint)sm;
    c->dma = dma_claim_unused_channel(false);
    if (c->dma < 0 || !pio_can_add_program(c->pio, &eeprom_capture_program)) {
        if (c->dma >= 0) dma_channel_unclaim((uint)c->dma);
        pio_sm_unclaim(c->pio, c->sm);
        return false;
    }
    dma_channel_set_irq0_enabled((uint)c->dma, false);
    dma_channel_set_irq1_enabled((uint)c->dma, false);
    uint16_t instructions[eeprom_capture_program.length];
    memcpy(instructions, eeprom_capture_program.instructions, sizeof(instructions));
    instructions[0] = pio_encode_wait_gpio(true, trigger_gpio);
    struct pio_program program = eeprom_capture_program;
    program.instructions = instructions;
    c->offset = pio_add_program(c->pio, &program);
    c->words = buffer;
    c->capacity_words = count;
    c->trigger_gpio = trigger_gpio;

    /* PIO input observation is independent of GPIO output-function selection.
     * Keep bus output enables off under SIO; no PIO pin-output instructions. */
    for (uint pin = bus_base; pin < bus_base + 2u; ++pin) {
        gpio_init(pin);
        gpio_set_dir(pin, GPIO_IN);
        gpio_disable_pulls(pin);
    }
    pio_set_input_sync_bypass_with_mask(c->pio, 0,
        (3u << bus_base) | (1u << trigger_gpio));
    pio_sm_config config = eeprom_capture_program_get_default_config(c->offset);
    sm_config_set_in_pins(&config, bus_base);
    sm_config_set_in_shift(&config, true, true, 32);
    sm_config_set_clkdiv_int_frac(&config, 3, 0); /* 40 MHz / 2 = 20 Msps */
    sm_config_set_fifo_join(&config, PIO_FIFO_JOIN_NONE);
    pio_sm_init(c->pio, c->sm, c->offset, &config);
    c->initialized = true;
    return true;
}

bool cap_arm(cap_t *c) {
    if (!c || !c->initialized || c->armed || gpio_get(c->trigger_gpio) ||
        clock_get_hz(clk_sys) != CAP_SYS_HZ) return false;
    pio_sm_set_enabled(c->pio, c->sm, false);
    if (!stop_dma(c)) return false;
    pio_interrupt_clear(c->pio, c->sm);
    pio_sm_restart(c->pio, c->sm);
    pio_sm_clkdiv_restart(c->pio, c->sm);

    /* Temporarily restore TX FIFO to load X while stopped, then join for RX. */
    hw_clear_bits(&c->pio->sm[c->sm].shiftctrl, PIO_SM0_SHIFTCTRL_FJOIN_RX_BITS);
    pio_sm_clear_fifos(c->pio, c->sm);
    pio_sm_put(c->pio, c->sm, c->capacity_words * CAP_SAMPLES_PER_WORD - 1u);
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
    dma_channel_configure((uint)c->dma, &config, c->words,
                          &c->pio->rxf[c->sm], c->capacity_words, true);
    c->armed = true;
    pio_sm_set_enabled(c->pio, c->sm, true);
    return true;
}

uint32_t cap_loss(cap_t *c) {
    if (!c || !c->initialized) return CAP_LOSS_PROGRESS;
    if (c->pio->fdebug & (1u << (PIO_FDEBUG_RXSTALL_LSB + c->sm)))
        c->loss |= CAP_LOSS_RXSTALL;
    if (dma_channel_hw_addr((uint)c->dma)->ctrl_trig & DMA_CH0_CTRL_TRIG_AHB_ERROR_BITS)
        c->loss |= CAP_LOSS_DMA;
    if (clock_get_hz(clk_sys) != CAP_SYS_HZ) c->loss |= CAP_LOSS_CLOCK;
    return c->loss;
}

uint32_t cap_available_words(cap_t *c) {
    if (!c || !c->initialized) return 0;
    if (!c->armed) return c->available;
    dma_channel_hw_t *hw = dma_channel_hw_addr((uint)c->dma);
    uint32_t remaining = hw->transfer_count;
    uintptr_t next = hw->write_addr, base = (uintptr_t)c->words;
    /* Both registers advance only on completed writes. The older/minimum
     * prefix is safe even if DMA advances between these two register reads. */
    __dmb();
    __compiler_memory_barrier();
    if (remaining > c->capacity_words || next < base ||
        next - base > c->capacity_words * sizeof(uint32_t) || (next - base) % 4u) {
        c->loss |= CAP_LOSS_PROGRESS;
        return c->available;
    }
    uint32_t by_count = c->capacity_words - remaining;
    uint32_t by_address = (uint32_t)((next - base) / sizeof(uint32_t));
    uint32_t safe = by_count < by_address ? by_count : by_address;
    if (safe < c->available) c->loss |= CAP_LOSS_PROGRESS;
    else c->available = safe;
    return c->available;
}

bool cap_done(cap_t *c) {
    if (!c || !c->initialized) return false;
    if (c->armed && pio_interrupt_get(c->pio, c->sm) &&
        !dma_channel_is_busy((uint)c->dma) &&
        cap_available_words(c) == c->capacity_words && !cap_loss(c)) c->complete = true;
    return c->complete && !cap_loss(c);
}

void cap_stop(cap_t *c) {
    if (!c || !c->initialized || !c->armed) return;
    (void)cap_done(c);
    pio_sm_set_enabled(c->pio, c->sm, false);
    (void)cap_available_words(c);
    (void)cap_loss(c);
    /* Keep the already committed prefix even if an in-flight write finishes
     * during abort. No DMA interrupts are enabled (RP2040 abort erratum E13). */
    (void)stop_dma(c);
    __dmb();
    c->armed = false;
}

uint8_t cap_read_sample(const cap_t *c, uint32_t index) {
    return (uint8_t)((c->words[index / CAP_SAMPLES_PER_WORD] >>
                     (2u * (index % CAP_SAMPLES_PER_WORD))) & 3u);
}
