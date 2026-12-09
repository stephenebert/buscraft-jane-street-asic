#include "host.h"
#include "eeprom_program.h"
#include <string.h>

static uint64_t now(eh_host *h) { return h->hal.now_us(h->hal.context); }
static void delay(eh_host *h, uint32_t us) { h->hal.delay_us(h->hal.context, us); }
static uint32_t gpio(eh_host *h) { return h->hal.read_gpio(h->hal.context); }
static void put(eh_host *h, uint32_t mask, uint32_t value) {
    h->hal.write_gpio(h->hal.context, mask, value);
}
static uint8_t status(eh_host *h) { return (uint8_t)(gpio(h) >> 12); }
static void event(eh_host *h, uint32_t kind, uint64_t cycle, uint32_t value) {
    if (h->hal.event) h->hal.event(h->hal.context, kind, cycle, value);
}
static uint64_t cycle(eh_host *h) {
    uint32_t words = h->hal.available(h->hal.context);
    return words ? (uint64_t)words * 16u - 1u : 0;
}
static bool abort_host(eh_host *h, eh_error reason) {
    if (h->error == EH_OK) h->error = reason;
    put(h, EH_RESET | EH_TRIGGER, 0);
    if (h->started_us) h->elapsed_us=now(h)-h->started_us;
    if (!h->session.aborted) (void)ep_abort(&h->session, h->error, cycle(h));
    event(h, EH_TRACE_ABORT, cycle(h), h->error);
    return false;
}
static bool model_ok(eh_host *h, ep_result result) {
    if (result == EP_OK) return true;
    h->model_error = result;
    return abort_host(h, EH_SESSION);
}

/* Word-wise idle skipping keeps long flat stretches inexpensive. Boundary
 * timestamps come from sample indices, never from when the CPU notices them. */
static bool drain_capture(eh_host *h) {
    uint32_t count = h->hal.available(h->hal.context);
    if (count < h->scanned_words || count >= EH_CAPTURE_WORDS ||
        h->hal.capture_loss(h->hal.context)) return abort_host(h, EH_CAPTURE_LOSS);
    for (; h->scanned_words < count; ++h->scanned_words) {
        uint32_t word = h->hal.word(h->hal.context, h->scanned_words);
        if (word == (uint32_t)h->previous_pads * UINT32_C(0x55555555)) continue;
        for (uint32_t j=0; j<16; ++j) {
            uint8_t pads = (uint8_t)((word >> (2*j)) & 3u);
            uint8_t old = h->previous_pads;
            if ((pads & 2u) && (old & 2u) && ((pads ^ old) & 1u)) {
                if (h->queue_write - h->queue_read == 16u)
                    return abort_host(h, EH_CAPTURE_LOSS);
                eh_boundary *b = &h->queue[h->queue_write++ & 15u];
                b->kind = (pads & 1u) ? EH_TRACE_STOP : EH_TRACE_START;
                b->cycle = (uint64_t)h->scanned_words * 16u + j;
            }
            h->previous_pads = pads;
        }
    }
    h->samples = count * 16u;
    return true;
}
static bool healthy(eh_host *h) {
    if (h->error != EH_OK) return false;
    if (h->deadline && now(h) >= h->deadline) return abort_host(h, EH_TIMEOUT);
    uint8_t s = status(h);
    if (s & 0x40u) return abort_host(h, EH_CORE_FAULT);
    if (s & 0x80u) return abort_host(h, EH_LOADER_ERROR);
    return drain_capture(h);
}
static bool command(eh_host *h, uint8_t cmd, uint8_t data) {
    if (!healthy(h)) return false;
    if (!!(gpio(h) & EH_ACK) != h->request) return abort_host(h, EH_ACK_DESYNC);
    put(h, 0x6ffu, data | ((uint32_t)cmd << 9));
    delay(h, 1); /* Full microsecond bundled-data setup before toggle. */
    if (!healthy(h)) return false;
    h->request = !h->request;
    put(h, EH_REQUEST, h->request ? EH_REQUEST : 0);
    uint64_t end = now(h) + 100u;
    while (!!(gpio(h) & EH_ACK) != h->request) {
        if (!healthy(h)) return false;
        if (now(h) >= end) return abort_host(h, EH_ACK_TIMEOUT);
        delay(h, 1);
    }
    delay(h, 1); /* Associated status settles before use. */
    ++h->commands;
    return healthy(h);
}
static bool stage(eh_host *h, uint8_t reg, uint8_t value) {
    return command(h, 1, value) && command(h, 3, reg);
}
static bool wait_pause(eh_host *h, unsigned done_mode) {
    while (healthy(h)) {
        if ((status(h) & 0x30u) == 0x30u) return true;
        if ((gpio(h) & EH_DONE) && done_mode != 2u) {
            if (done_mode == 1u) return false; /* Caller validates final shape. */
            return abort_host(h, EH_UNEXPECTED_DONE);
        }
        delay(h, 1);
    }
    return false;
}
static bool arm(eh_host *h, uint8_t pc) {
    if ((status(h) & 0x30u) != 0x30u) return abort_host(h, EH_SHAPE);
    return stage(h, 7, pc) && command(h, 3, 5);
}
static bool routine(eh_host *h, uint8_t pc) { return arm(h, pc) && wait_pause(h, false); }
static bool boundary(eh_host *h, uint32_t kind) {
    while (healthy(h)) {
        if (h->queue_read != h->queue_write) {
            eh_boundary b = h->queue[h->queue_read++ & 15u];
            if (b.kind != kind) return abort_host(h, EH_BOUNDARY_ORDER);
            event(h, kind, b.cycle, 0);
            return model_ok(h, kind == EH_TRACE_START ? ep_observe_start(&h->session, b.cycle)
                                                      : ep_observe_stop(&h->session, b.cycle));
        }
        delay(h, 1);
    }
    return false;
}
static bool rx(eh_host *h, uint8_t *value) {
    if (!command(h, 3, 3)) return false;
    *value = status(h) & 15u;
    if (!command(h, 3, 4)) return false;
    *value |= (uint8_t)((status(h) & 15u) << 4);
    return true;
}
static bool observed_byte(eh_host *h, uint8_t expected, bool receive) {
    uint8_t value;
    if ((receive && !routine(h, EP_PC_RECEIVE)) || !rx(h, &value)) return false;
    event(h, EH_TRACE_BYTE, cycle(h), value);
    if (value != expected) return abort_host(h, EH_SHAPE);
    return model_ok(h, ep_observe_byte(&h->session, value, cycle(h)));
}
static uint8_t reverse(uint8_t v) {
    v=(uint8_t)(((v & 0x55u)<<1)|((v>>1)&0x55u));
    v=(uint8_t)(((v & 0x33u)<<2)|((v>>2)&0x33u));
    return (uint8_t)((v<<4)|(v>>4));
}
static bool respond(eh_host *h, ep_kind kind, uint8_t *value) {
    ep_proposal proposal;
    ep_grant grant;
    if (!healthy(h) || !model_ok(h, ep_prepare(&h->session, kind, cycle(h), &proposal))) return false;
    event(h, EH_TRACE_PROPOSAL, cycle(h), ((uint32_t)kind << 8) | proposal.divergent);
    ep_choice choice = EP_NONE;
    if (proposal.divergent) {
        ++h->decisions;
        if (h->decisions != 1) return abort_host(h, EH_SHAPE);
        uint64_t end = now(h) + h->decision_us;
        while (now(h) < end) { if (!healthy(h)) return false; delay(h, 1); }
        choice = h->policy;
    }
    if (!healthy(h)) return false; /* Recheck deadline/loss after a delayed decision. */
    if (!model_ok(h, ep_authorize(&h->session, proposal.id, choice, cycle(h), &grant))) return false;
    event(h, EH_TRACE_GRANT, cycle(h), grant.value);
    uint8_t pc = kind == EP_READ ? EP_PC_TRANSMIT : grant.value ? EP_PC_NACK : EP_PC_ACK;
    if (kind == EP_READ && !stage(h, 6, reverse(grant.value))) return false;
    if (!stage(h, 7, pc) || !healthy(h)) return false;
    /* The 200us profile margin allows for the 100us ACK timeout, the declared
     * 5us remaining controller low phase and modeled HAL costs. Word packing,
     * FIFO/DMA service latency and physical CPU latency are measurement gates.
     * Clock calibration also requires measurements. */
    if (!model_ok(h, ep_mark_launched(&h->session, grant.id, cycle(h), EH_GUARD_CYCLES))) return false;
    event(h, EH_TRACE_LAUNCH, cycle(h), grant.value);
    if (!command(h, 3, 5) || !wait_pause(h, false)) return false;
    *value = grant.value;
    if (kind == EP_READ) {
        uint8_t nack;
        if (!rx(h, &nack)) return false;
        event(h, EH_TRACE_MASTER_ACK, cycle(h), nack & 1u);
        if (!(nack & 1u)) return abort_host(h, EH_SHAPE);
        if (!model_ok(h, ep_observe_master_ack(&h->session, 1, cycle(h)))) return false;
        h->read_valid = true;
        h->last_read = grant.value;
    } else if (grant.value) ++h->nacks;
    return true;
}

void eh_init(eh_host *h, eh_hal hal, ep_choice policy, uint8_t mask, uint32_t decision_us) {
    memset(h, 0, sizeof(*h));
    h->hal=hal; h->policy=policy; h->model_mask=mask; h->decision_us=decision_us;
    h->previous_pads=3;
}
bool eh_run(eh_host *h) {
    if (h->policy != EP_INSTANT && h->policy != EP_BUSY) return abort_host(h, EH_ARGUMENT);
    if (!model_ok(h, ep_init(&h->session, h->model_mask, false, 0x35))) return false;
    put(h, EH_RESET | EH_TRIGGER | EH_REQUEST | 0x6ffu, 0);
    delay(h, 10);
    put(h, EH_RESET, EH_RESET);
    delay(h, 5);
    if (gpio(h) & (EH_ACK | EH_DONE)) return abort_host(h, EH_ACK_DESYNC);
    if (!command(h, 3, 2) || !command(h, 0, 0)) return false;
    for (unsigned i=0; i<EP_WORD_COUNT; ++i)
        if (!command(h, 1, (uint8_t)eeprom_program[i]) ||
            !command(h, 2, (uint8_t)(eeprom_program[i] >> 8))) return false;
    if (((gpio(h) >> 26) & 3u) != 3u) return abort_host(h, EH_SHAPE);
    h->started_us=now(h); h->deadline=h->started_us + EH_STAGE_US;
    if (!command(h, 3, 1) || !wait_pause(h, false) || !arm(h, EP_PC_START)) return false;
    put(h, EH_TRIGGER, EH_TRIGGER); h->triggered=true;
    for (;;) {
        if (!wait_pause(h, true)) {
            if (h->error != EH_OK) return false;
            if (h->transfers < 2 || h->queue_read != h->queue_write || h->previous_pads != 3)
                return abort_host(h, EH_UNEXPECTED_DONE);
            break;
        }
        if (h->transfers == 3 || !boundary(h, EH_TRACE_START) || !observed_byte(h, 0xa0, false))
            return h->error == EH_OK ? abort_host(h, EH_SHAPE) : false;
        uint8_t ack;
        if (!respond(h, EP_ACK, &ack)) return false;
        if (!ack) {
            if (!observed_byte(h, 3, true) || !respond(h, EP_ACK, &ack) || ack)
                return h->error == EH_OK ? abort_host(h, EH_SHAPE) : false;
            if (h->transfers == 0) {
                if (!observed_byte(h, 0xca, true) || !respond(h, EP_ACK, &ack) || ack)
                    return h->error == EH_OK ? abort_host(h, EH_SHAPE) : false;
            } else {
                if (!routine(h, EP_PC_BOUNDARY) || !boundary(h, EH_TRACE_START) ||
                    !observed_byte(h, 0xa1, true) || !respond(h, EP_ACK, &ack)) return false;
                if (!ack && !respond(h, EP_READ, &ack)) return false;
            }
        } else if (!h->transfers) return abort_host(h, EH_SHAPE);
        /* Controller STOP detection can raise DONE before the synchronized
         * frontend reaches PAUSE. Still require both PAUSE and captured STOP. */
        if (!arm(h, EP_PC_FINAL_STOP) || !wait_pause(h, 2) || !boundary(h, EH_TRACE_STOP)) return false;
        ++h->transfers;
        if (!arm(h, EP_PC_START)) return false;
    }
    h->elapsed_us=now(h)-h->started_us;
    put(h, EH_RESET | EH_TRIGGER, 0);
    return true;
}
const char *eh_error_str(eh_error e) {
    static const char *names[]={"ok","argument","timeout","ack_timeout","ack_desync",
        "core_fault","loader_error","capture_loss","boundary_order","session","shape","unexpected_done"};
    return (unsigned)e < sizeof(names)/sizeof(names[0]) ? names[e] : "unknown";
}
