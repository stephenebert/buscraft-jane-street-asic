/* Native fake GPIO/engine transport. This is not an RTL or STM32 simulator. */
#include "protocol_host.h"
#include "breakpoint_program.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

typedef struct {
    uint64_t us, data_since, ack_due;
    uint32_t outputs;
    uint8_t status, ack, staged, pc, tx, count, rx, address;
    bool pending, staged_valid, stuck_ack, reject, engine_fault, stuck_helper;
    uint16_t memory[64];
    unsigned loaded, calls, resets, release_calls, turnarounds;
    unsigned rx_head, rx_tail;
    uint8_t rx_bits[128];
    unsigned packet_phase, packet_bits, packet_turns, headers, waits_left;
    uint8_t header, ack_override;
    uint32_t write_value, tar, posted, csw, phase;
    bool parity_bad, halted, resume_stuck, halt_stuck, was_halted, buggy_target;
    bool complete, released_before_resume, hold, no_completion, complete_on_resume;
    uint8_t tx_log[16384];
    unsigned tx_length;
} fake;

static unsigned odd(uint32_t value) {
    unsigned result = 0;
    for (unsigned i = 0; i < 32; ++i) result ^= (value >> i) & 1u;
    return result;
}
static void queue_bits(fake *f, uint32_t value, unsigned width) {
    for (unsigned i = 0; i < width; ++i) {
        assert(f->rx_tail < sizeof(f->rx_bits));
        f->rx_bits[f->rx_tail++] = (uint8_t)((value >> i) & 1u);
    }
}
static uint32_t memory_read(fake *f) {
    if (f->tar == 0xe000edf0u) return 0x10000u | (f->halted ? 1u << 17 : 0);
    if (f->tar == 0xe0042000u) return 0x10010410u;
    if (f->tar == 0x20000000u) return f->phase;
    return 0xa5963c81u;
}
static uint32_t debug_read(fake *f, bool ap, unsigned address) {
    if (!ap) {
        if (address == 0) return 0x1ba01477u;
        if (address == 4) return 0xf0000000u;
        if (address == 12) return f->posted;
    } else if (address == 12) {
        uint32_t previous = f->posted;
        f->posted = memory_read(f);
        return previous;
    }
    return 0;
}
static void debug_write(fake *f, bool ap, unsigned address, uint32_t value) {
    if (!ap) return;
    if (address == 0) f->csw = value;
    if (address == 4) f->tar = value;
    if (address == 12 && f->tar == 0xe000edf0u) {
        assert((value >> 16) == 0xa05f);
        if (value & 2) {
            if (!f->halt_stuck) f->halted = true;
            f->was_halted = true;
        } else if (!(f->was_halted && f->resume_stuck)) {
            f->halted = false;
            if (f->was_halted && f->complete_on_resume) f->complete = true;
        }
    }
}

static void begin_packet(fake *f, uint8_t header) {
    assert(((header >> 5) & 1u) == odd((header >> 1) & 15u));
    assert(f->rx_head == f->rx_tail);
    f->rx_head = f->rx_tail = 0;
    f->header = header;
    f->headers++;
    f->packet_turns = f->packet_bits = 0;
    f->write_value = 0;
    unsigned ack = 1;
    if (f->waits_left) { --f->waits_left; ack = 2; }
    if (f->ack_override) ack = f->ack_override;
    queue_bits(f, ack, 3);
    bool read = !!(header & 4);
    f->packet_phase = ack != 1 || read ? 1 : 2;
    if (ack == 1 && read) {
        uint32_t value = debug_read(f, !!(header & 2), ((header >> 3) & 3u) * 4);
        queue_bits(f, value, 32);
        queue_bits(f, odd(value) ^ f->parity_bad, 1);
    }
}

static void wire_tx(fake *f, uint8_t value, unsigned width) {
    for (unsigned i = 0; i < width; ++i) {
        assert(f->tx_length < sizeof(f->tx_log));
        f->tx_log[f->tx_length++] = (uint8_t)((value >> i) & 1u);
    }
    if (f->packet_phase == 0) {
        if (width == 8 && (value & 0xc1u) == 0x81u) begin_packet(f, value);
        return; /* Line resets, SWJ switch and idle clocks. */
    }
    if (f->packet_phase == 1) {
        assert(width == 8 && value == 0); /* Explicit idle clocks. */
        assert(f->rx_head == f->rx_tail && f->packet_turns == 2);
        f->packet_phase = 0;
        return;
    }
    assert(f->packet_phase == 2 && f->packet_turns == 2);
    if (f->packet_bits < 32) {
        assert(width == 8);
        f->write_value |= (uint32_t)value << f->packet_bits;
        f->packet_bits += width;
    } else {
        assert(width == 1 && (value & 1u) == odd(f->write_value));
        debug_write(f, !!(f->header & 2), ((f->header >> 3) & 3u) * 4, f->write_value);
        f->packet_phase = 1;
    }
}

static void run_helper(fake *f) {
    if (f->pc == BP_MONITOR) { f->status = PH_RUNNING; return; }
    if (f->pc == BP_SWD_TX) wire_tx(f, f->tx, f->count);
    else if (f->pc == BP_SWD_RX) {
        f->rx = 0;
        for (unsigned i = 0; i < f->count; ++i) {
            assert(f->rx_head < f->rx_tail);
            f->rx = (uint8_t)((f->rx >> 1) | (f->rx_bits[f->rx_head++] << 7));
        }
    } else if (f->pc == BP_SWD_RELEASE) {
        ++f->turnarounds;
        ++f->packet_turns;
    } else if (f->pc == BP_RELEASE_HOLD) {
        ++f->release_calls;
        if (f->halted) f->released_before_resume = true;
        f->hold = false;
        f->complete = !f->no_completion;
    } else assert(false);
    f->status = f->stuck_helper ? PH_RUNNING : PH_RUNNING | PH_EVENT;
}

static void command(fake *f) {
    uint8_t data = f->outputs & 255u;
    unsigned cmd = (f->outputs >> 9) & 3u;
    ++f->calls;
    if (f->reject) { f->status |= PH_LOADER_ERROR; return; }
    if (f->engine_fault) { f->status |= PH_FAULT; return; }
    if (cmd == 0) { f->address = data; return; }
    if (cmd == 1) { f->staged = data; f->staged_valid = true; return; }
    if (cmd == 2) {
        assert(f->staged_valid && f->address < 64);
        f->memory[f->address++] = (uint16_t)((data << 8) | f->staged);
        f->staged_valid = false;
        ++f->loaded;
        return;
    }
    switch (data) {
    case 0: f->status = 0; f->hold = false; break;
    case 1: f->status = PH_RUNNING | PH_EVENT; break;
    case 2: f->loaded = 0; f->address = 0; break;
    case 3: f->status = (f->status & 0xf0u) | (f->rx & 15u); break;
    case 4: f->status = (f->status & 0xf0u) | (f->rx >> 4); break;
    case 5: run_helper(f); break;
    case 6: assert(f->staged_valid); f->tx = f->staged; f->staged_valid = false; break;
    case 7: assert(f->staged_valid); f->pc = f->staged; f->staged_valid = false; break;
    case 8: assert(f->staged_valid); f->count = f->staged; f->staged_valid = false; break;
    default: assert(false);
    }
}

static void service(fake *f) {
    if (f->pending && !f->stuck_ack && f->us >= f->ack_due) {
        command(f);
        f->ack = !!(f->outputs & PH_REQUEST);
        f->pending = false;
    }
}
static uint64_t fake_now(void *context) { return ((fake *)context)->us; }
static void fake_delay(void *context, uint32_t us) {
    fake *f = context; f->us += us; service(f);
}
static uint32_t fake_read(void *context) {
    fake *f = context; service(f);
    return (f->outputs & ~(PH_ACK | (0xffu << 12) | PH_COMPLETE)) |
           ((uint32_t)f->status << 12) | (f->ack ? PH_ACK : 0) |
           (f->complete ? PH_COMPLETE : 0);
}
static void fake_write(void *context, uint32_t mask, uint32_t value) {
    fake *f = context;
    uint32_t previous = f->outputs;
    f->outputs = (f->outputs & ~mask) | (value & mask);
    if ((mask & PH_RESET) && !(value & PH_RESET)) {
        ++f->resets; f->ack = 0; f->status = 0; f->pending = false; f->hold = false;
        return;
    }
    if (mask == 0x6ffu) { assert(!f->pending); f->data_since = f->us; }
    if ((previous ^ f->outputs) & PH_REQUEST) {
        assert(!f->pending && f->us - f->data_since >= 1);
        f->pending = true; f->ack_due = f->us + 1;
    }
    if (!(previous & PH_TRIGGER) && (f->outputs & PH_TRIGGER)) {
        assert(f->status == PH_RUNNING);
        f->phase = f->buggy_target ? 3 : 2;
        f->complete = f->buggy_target;
        f->hold = true;
        f->status = PH_RUNNING | PH_EVENT;
    }
}
static void setup(fake *f, ph_host *h) {
    memset(f, 0, sizeof(*f));
    f->phase = 1;
    ph_init(h, (ph_hal){f, fake_now, fake_delay, fake_read, fake_write});
    assert(ph_reset(h));
}
static void boot(fake *f, ph_host *h) {
    setup(f, h);
    assert(ph_load(h, breakpoint_program, BP_WORD_COUNT));
    assert(f->loaded == 57 && memcmp(f->memory, breakpoint_program, sizeof(breakpoint_program)) == 0);
    assert(ph_start(h));
}

static void test_loader_faults(void) {
    fake f; ph_host h;
    setup(&f, &h); f.stuck_ack = true;
    assert(!ph_command(&h, 0, 0) && h.error == PH_ACK_TIMEOUT);
    assert(!(f.outputs & PH_RESET) && f.us < 200);
    setup(&f, &h); f.ack = 1;
    assert(!ph_command(&h, 0, 0) && h.error == PH_ACK_DESYNC);
    setup(&f, &h); f.reject = true;
    assert(!ph_command(&h, 0, 0) && h.error == PH_COMMAND_REJECTED);
    setup(&f, &h); f.engine_fault = true;
    assert(!ph_command(&h, 0, 0) && h.error == PH_ENGINE_FAULT);
    setup(&f, &h); h.stage_deadline = f.us + 2;
    assert(!ph_command(&h, 0, 0) && h.error == PH_STAGE_TIMEOUT);
    setup(&f, &h); f.status = PH_RUNNING;
    assert(!ph_wait_pause(&h, 10) && h.error == PH_STATUS_TIMEOUT);
    puts("PASS loader: setup/hold, stuck ACK, stale ACK, rejected request, fault, deadlines");
}

static void test_swd(void) {
    fake f; ph_host h; uint32_t value;
    boot(&f, &h); f.waits_left = 1;
    assert(ph_swd_transfer(&h, false, true, 0, &value));
    assert(value == 0x1ba01477 && h.waits == 1 && h.transfers == 2);
    assert(f.header == 0xa5 && f.turnarounds == 4);
    assert(ph_write_word(&h, 0xe000edf0, 0xa05f0003) && f.halted);
    assert(ph_read_word(&h, 0xe000edf0, &value) && (value & (1u << 17)));
    boot(&f, &h); f.parity_bad = true;
    assert(!ph_swd_transfer(&h, false, true, 0, &value) && h.error == PH_SWD_PARITY);
    assert(!(f.outputs & PH_RESET));
    boot(&f, &h); f.waits_left = 4;
    assert(!ph_swd_transfer(&h, false, true, 0, &value) && h.error == PH_SWD_ACK);
    assert(h.transfers == 4 && h.waits == 3);
    boot(&f, &h); f.ack_override = 4;
    assert(!ph_swd_transfer(&h, false, true, 0, &value) && h.error == PH_SWD_ACK);
    boot(&f, &h); f.stuck_helper = true;
    assert(!ph_swd_transfer(&h, false, true, 0, &value) && h.error == PH_STATUS_TIMEOUT);
    assert(!(f.outputs & PH_RESET));
    puts("PASS SWD: header/parity, turnarounds, posted AP reads, WAIT bound, FAULT, bad parity");
}

static void test_demo(void) {
    fake f; ph_host h;
    boot(&f, &h);
    assert(ph_prearm(&h));
    assert(f.csw == 0x23000002 && f.tar == 0xe000edf0);
    assert(f.tx_length >= 126);
    for (unsigned i = 0; i < 51; ++i) assert(f.tx_log[i] == 1);
    for (unsigned i = 0; i < 16; ++i) assert(f.tx_log[51+i] == ((0xe79eu >> i) & 1u));
    for (unsigned i = 0; i < 51; ++i) assert(f.tx_log[67+i] == 1);
    for (unsigned i = 0; i < 8; ++i) assert(f.tx_log[118+i] == 0);
    assert(ph_breakpoint_demo(&h));
    assert(h.held_phase == 2 && !h.application_mismatch && h.resumed && h.hold_released);
    assert(!f.halted && !f.hold && !f.released_before_resume && f.release_calls == 1);
    printf("PASS clean demo: %u commands, %u SWD transfers, %llu fake us\n",
           h.commands, h.transfers, (unsigned long long)f.us);

    boot(&f, &h); assert(ph_prearm(&h)); f.buggy_target = true;
    assert(ph_breakpoint_demo(&h) && h.application_mismatch && h.held_phase == 3);
    assert(h.resumed && h.hold_released && !f.halted && !f.released_before_resume);

    boot(&f, &h); assert(ph_prearm(&h)); f.complete_on_resume = true;
    assert(ph_breakpoint_demo(&h) && h.application_mismatch && h.held_phase == 2);
    assert(h.completion_before_release && h.resumed && h.hold_released);

    boot(&f, &h); assert(ph_prearm(&h)); f.resume_stuck = true;
    assert(!ph_breakpoint_demo(&h) && h.error == PH_RESUME_TIMEOUT);
    assert(f.release_calls == 0 && h.target_may_be_halted && !(f.outputs & PH_RESET));

    boot(&f, &h); assert(ph_prearm(&h)); f.halt_stuck = true;
    assert(!ph_breakpoint_demo(&h) && h.error == PH_HALT_TIMEOUT && f.release_calls == 0);

    boot(&f, &h); assert(ph_prearm(&h)); f.no_completion = true;
    assert(!ph_breakpoint_demo(&h) && h.error == PH_COMPLETION);
    assert(h.resumed && h.hold_released && !h.target_may_be_halted);
    puts("PASS recovery: early application completion resumes/releases; uncertain debug state resets");
}

int main(void) {
    test_loader_faults();
    test_swd();
    test_demo();
    puts("Native fake-HAL checks passed; no board timing or physical SWD claim.");
    return 0;
}
