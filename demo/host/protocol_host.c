#include "protocol_host.h"
#include "breakpoint_program.h"
#include <string.h>

#define DHCSR 0xe000edf0u
#define RAM_PHASE 0x20000000u
#define S_HALT (1u << 17)
#define ACK_US 100u
#define HELPER_US 500u

static uint64_t now(ph_host *h) { return h->hal.now_us(h->hal.context); }
static void delay(ph_host *h, uint32_t us) { h->hal.delay_us(h->hal.context, us); }
static uint32_t gpio(ph_host *h) { return h->hal.read_gpio(h->hal.context); }
static void put(ph_host *h, uint32_t mask, uint32_t value) {
    h->hal.write_gpio(h->hal.context, mask, value);
}
static uint8_t status(ph_host *h) { return (uint8_t)(gpio(h) >> 12); }

bool ph_abort(ph_host *h, ph_error reason) {
    if (h->error == PH_OK) h->error = reason;
    /* Emergency bus release is not a claim that the target CPU recovered. */
    put(h, PH_RESET | PH_TRIGGER, 0);
    return false;
}

static bool healthy(ph_host *h) {
    if (h->error != PH_OK) return false;
    if (h->stage_deadline && now(h) >= h->stage_deadline)
        return ph_abort(h, PH_STAGE_TIMEOUT);
    uint8_t s = status(h);
    if (s & PH_FAULT) return ph_abort(h, PH_ENGINE_FAULT);
    if (s & PH_LOADER_ERROR) return ph_abort(h, PH_COMMAND_REJECTED);
    return true;
}

void ph_init(ph_host *h, ph_hal hal) {
    memset(h, 0, sizeof(*h));
    h->hal = hal;
}

bool ph_reset(ph_host *h) {
    h->request = false;
    h->stage_deadline = 0;
    h->error = PH_OK;
    put(h, PH_RESET | PH_TRIGGER | PH_REQUEST | 0x6ffu, 0);
    delay(h, 10); /* At least one FPGA clock, if its 20 MHz clock is present. */
    put(h, PH_RESET, PH_RESET);
    delay(h, 5);
    if (gpio(h) & PH_ACK) return ph_abort(h, PH_ACK_DESYNC);
    return healthy(h);
}

bool ph_command(ph_host *h, uint8_t command, uint8_t data) {
    if (command > 3) return ph_abort(h, PH_ARGUMENT);
    if (!healthy(h)) return false;
    if (!!(gpio(h) & PH_ACK) != h->request)
        return ph_abort(h, PH_ACK_DESYNC);
    put(h, 0x6ffu, (uint32_t)data | ((uint32_t)command << 9));
    delay(h, 1); /* 1 us bundled-data setup, versus one 50 ns core period. */
    if (!healthy(h)) return false;
    h->request = !h->request;
    put(h, PH_REQUEST, h->request ? PH_REQUEST : 0);
    uint64_t deadline = now(h) + ACK_US;
    for (;;) {
        if (!healthy(h)) return false;
        if (!!(gpio(h) & PH_ACK) == h->request) break;
        if (now(h) >= deadline) return ph_abort(h, PH_ACK_TIMEOUT);
        delay(h, 1);
    }
    /* Keep bundled data stable and let ACK-associated status settle. */
    delay(h, 1);
    h->commands++;
    return healthy(h);
}

bool ph_load(ph_host *h, const uint16_t *words, size_t length) {
    if (!words || length == 0 || length > 64) return ph_abort(h, PH_ARGUMENT);
    if (!ph_command(h, 3, 2) || !ph_command(h, 0, 0)) return false;
    for (size_t i = 0; i < length; ++i)
        if (!ph_command(h, 1, (uint8_t)words[i]) ||
            !ph_command(h, 2, (uint8_t)(words[i] >> 8))) return false;
    return true;
}

bool ph_wait_pause(ph_host *h, uint32_t timeout_us) {
    uint64_t deadline = now(h) + timeout_us;
    for (;;) {
        if (!healthy(h)) return false;
        if ((status(h) & (PH_RUNNING | PH_EVENT)) == (PH_RUNNING | PH_EVENT))
            return true;
        if (now(h) >= deadline) return ph_abort(h, PH_STATUS_TIMEOUT);
        delay(h, 1);
    }
}

bool ph_start(ph_host *h) {
    h->stage_deadline = now(h) + PH_STAGE_US;
    return ph_command(h, 3, 1) && ph_wait_pause(h, HELPER_US);
}

static bool staged(ph_host *h, uint8_t control, uint8_t value) {
    return ph_command(h, 1, value) && ph_command(h, 3, control);
}

static bool routine(ph_host *h, uint8_t pc, int tx, unsigned count) {
    if (!healthy(h)) return false;
    if ((status(h) & 0x30u) != 0x30u) return ph_abort(h, PH_NOT_PAUSED);
    if (tx >= 0 && !staged(h, 6, (uint8_t)tx)) return false;
    if (count && !staged(h, 8, (uint8_t)count)) return false;
    return staged(h, 7, pc) && ph_command(h, 3, 5) &&
           ph_wait_pause(h, HELPER_US);
}

static bool tx_bits(ph_host *h, uint64_t value, unsigned bits) {
    for (unsigned i = 0; i < bits; i += 8) {
        unsigned width = bits - i < 8 ? bits - i : 8;
        if (!routine(h, BP_SWD_TX, (int)((value >> i) & 255u), width)) return false;
    }
    return true;
}

static bool rx_bits(ph_host *h, unsigned bits, uint32_t *value) {
    *value = 0;
    for (unsigned i = 0; i < bits; i += 8) {
        unsigned width = bits - i < 8 ? bits - i : 8;
        if (!routine(h, BP_SWD_RX, -1, width) || !ph_command(h, 3, 3)) return false;
        uint8_t byte = status(h) & 15u;
        if (!ph_command(h, 3, 4)) return false;
        byte |= (uint8_t)((status(h) & 15u) << 4);
        *value |= (uint32_t)(byte >> (8 - width)) << i;
    }
    return true;
}

static bool turnaround(ph_host *h) { return routine(h, BP_SWD_RELEASE, -1, 0); }
static unsigned parity(uint32_t value) {
    value ^= value >> 16; value ^= value >> 8; value ^= value >> 4;
    return (0x6996u >> (value & 15u)) & 1u;
}

bool ph_swd_transfer(ph_host *h, bool ap, bool read, uint8_t address, uint32_t *value) {
    if (!value || address > 12 || (address & 3)) return ph_abort(h, PH_ARGUMENT);
    uint8_t fields = (uint8_t)((ap ? 1u : 0u) | (read ? 2u : 0u) |
                               ((address >> 2) << 2));
    uint8_t header = (uint8_t)(0x81u | (fields << 1) | (parity(fields) << 5));
    for (unsigned attempt = 0; attempt < 4; ++attempt) {
        uint32_t ack;
        h->transfers++;
        if (!tx_bits(h, header, 8) || !turnaround(h) || !rx_bits(h, 3, &ack)) return false;
        if (ack != 1) {
            /* Default overrun detection is disabled: WAIT has no data phase. */
            if (!turnaround(h) || !tx_bits(h, 0, 8)) return false;
            if (ack == 2 && attempt < 3) { h->waits++; continue; }
            return ph_abort(h, PH_SWD_ACK);
        }
        if (read) {
            uint32_t received, check;
            if (!rx_bits(h, 32, &received) || !rx_bits(h, 1, &check) ||
                !turnaround(h) || !tx_bits(h, 0, 8)) return false;
            if (check != parity(received)) return ph_abort(h, PH_SWD_PARITY);
            *value = received;
        } else if (!turnaround(h) || !tx_bits(h, *value, 32) ||
                   !tx_bits(h, parity(*value), 1) || !tx_bits(h, 0, 8)) return false;
        return true;
    }
    return ph_abort(h, PH_SWD_ACK);
}

static bool swd_write(ph_host *h, bool ap, uint8_t address, uint32_t value) {
    return ph_swd_transfer(h, ap, false, address, &value);
}
static bool swd_read(ph_host *h, bool ap, uint8_t address, uint32_t *value) {
    return ph_swd_transfer(h, ap, true, address, value);
}
bool ph_read_word(ph_host *h, uint32_t address, uint32_t *value) {
    uint32_t posted;
    return swd_write(h, true, 4, address) && swd_read(h, true, 12, &posted) &&
           swd_read(h, false, 12, value);
}
bool ph_write_word(ph_host *h, uint32_t address, uint32_t value) {
    uint32_t drain;
    return swd_write(h, true, 4, address) && swd_write(h, true, 12, value) &&
           swd_read(h, false, 12, &drain);
}

static bool confirm_halt(ph_host *h, bool halted) {
    uint32_t state;
    for (unsigned i = 0; i < 8; ++i) {
        if (!ph_read_word(h, DHCSR, &state)) return false;
        if (!!(state & S_HALT) == halted) return true;
    }
    return ph_abort(h, halted ? PH_HALT_TIMEOUT : PH_RESUME_TIMEOUT);
}

bool ph_prearm(ph_host *h) {
    /* SWJ selection, then a fresh SWD line reset and idle cycles. */
    if (!tx_bits(h, (UINT64_C(1) << 51) - 1, 51) || !tx_bits(h, 0xe79e, 16) ||
        !tx_bits(h, (UINT64_C(1) << 51) - 1, 51) || !tx_bits(h, 0, 8) ||
        !swd_read(h, false, 0, &h->idcode)) return false;
    if ((h->idcode & 0x0fffffffu) != 0x0ba01477u) return ph_abort(h, PH_IDENTITY);
    if (!swd_write(h, false, 0, 0x1e) || /* Clear sticky errors. */
        !swd_write(h, false, 4, 0x50000000)) return false;
    uint32_t power = 0;
    for (unsigned i = 0; i < 8; ++i) {
        if (!swd_read(h, false, 4, &power)) return false;
        if ((power & 0xa0000000u) == 0xa0000000u) break;
    }
    if ((power & 0xa0000000u) != 0xa0000000u) return ph_abort(h, PH_POWER_TIMEOUT);
    if (!swd_write(h, false, 8, 0) || !swd_write(h, true, 0, 0x23000002) ||
        !ph_read_word(h, 0xe0042000, &h->device_id)) return false;
    if ((h->device_id & 0xfffu) != 0x410u) return ph_abort(h, PH_IDENTITY);
    if (!ph_write_word(h, DHCSR, 0xa05f0001) || !confirm_halt(h, false)) return false;
    h->target_may_be_halted = false;
    uint32_t phase;
    if (!ph_read_word(h, RAM_PHASE, &phase)) return false;
    if (phase != 1) return ph_abort(h, PH_WITNESS);
    /* The first transfer after the boundary can request halt directly. */
    return swd_write(h, true, 4, DHCSR);
}

bool ph_breakpoint_demo(ph_host *h) {
    if (!healthy(h)) return false;
    if (gpio(h) & PH_COMPLETE) return ph_abort(h, PH_COMPLETION);
    /* Firmware monitor reloads LIMIT. Start our tighter budget before it. */
    h->stage_deadline = now(h) + PH_STAGE_US;
    if (!staged(h, 7, BP_MONITOR) || !ph_command(h, 3, 5)) return false;
    delay(h, 5); /* Monitor reaches its idle-bus WAITs before triggering. */
    if (!healthy(h) || (status(h) & 0x30u) != PH_RUNNING)
        return ph_abort(h, PH_NOT_PAUSED);
    put(h, PH_TRIGGER, PH_TRIGGER);
    delay(h, 10);
    put(h, PH_TRIGGER, 0);
    if (!ph_wait_pause(h, 5000)) return false;
    h->completion_before_release = !!(gpio(h) & PH_COMPLETE);
    h->target_may_be_halted = true; /* A timed-out write might still take effect. */
    uint32_t drain;
    if (!swd_write(h, true, 12, 0xa05f0003) || !swd_read(h, false, 12, &drain) ||
        !confirm_halt(h, true) || !ph_read_word(h, RAM_PHASE, &h->held_phase)) return false;
    /* An application assertion is evidence, not a reason to abandon a halt. */
    h->application_checked = true;
    h->application_mismatch = h->held_phase != 2 || h->completion_before_release;
    if (!ph_write_word(h, DHCSR, 0xa05f0001) || !confirm_halt(h, false)) return false;
    h->target_may_be_halted = false;
    h->resumed = true;
    /* Include completion that appeared while resuming but before bus release. */
    h->completion_before_release |= !!(gpio(h) & PH_COMPLETE);
    h->application_mismatch |= h->completion_before_release;
    if (!routine(h, BP_RELEASE_HOLD, -1, 0)) return false;
    h->hold_released = true;
    uint64_t deadline = now(h) + 5000;
    while (!(gpio(h) & PH_COMPLETE)) {
        if (!healthy(h)) return false;
        if (now(h) >= deadline) return ph_abort(h, PH_COMPLETION);
        delay(h, 1);
    }
    /* PA1 is an application claim. The board adapter separately checks STOP/FIFO. */
    if (!ph_command(h, 3, 0)) return false;
    h->stage_deadline = 0;
    return true;
}

const char *ph_error_name(ph_error e) {
    static const char *const names[] = {
        "ok", "ack timeout", "ack desynchronized", "engine fault", "loader rejected",
        "status timeout", "stage deadline", "not paused", "SWD ACK", "SWD parity",
        "identity mismatch", "power timeout", "halt timeout", "resume timeout",
        "RAM witness mismatch", "target completion timeout", "invalid argument"
    };
    return (unsigned)e < sizeof(names) / sizeof(names[0]) ? names[e] : "unknown";
}
