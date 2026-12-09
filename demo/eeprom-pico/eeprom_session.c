#include "eeprom_session.h"

#include <limits.h>
#include <stddef.h>
#include <string.h>

static uint8_t active(const ep_session *s)
{
    return s->selected == EP_NONE ? s->enabled_mask : (uint8_t)s->selected;
}

static void advance_model(ep_model *m, uint64_t now)
{
    if (m->programming && m->deadline_valid && now >= m->busy_until) {
        m->memory[m->pending_write.address] = m->pending_write.value;
        m->pending_write.present = false;
        m->programming = false;
        m->deadline_valid = false;
        m->busy_until = 0;
    }
}

ep_result ep_init(ep_session *s, uint8_t mask, bool busy_forever, uint32_t initial)
{
    if (s == NULL || mask == 0 || mask > EP_MASK_PAIRED || initial > UINT8_MAX)
        return EP_ERR_ARGUMENT;
    memset(s, 0, sizeof(*s));
    s->enabled_mask = mask;
    s->busy_forever = busy_forever;
    for (unsigned i = 0; i < 2; ++i) {
        memset(s->models[i].memory, (int)initial, EP_MEMORY_SIZE);
        s->models[i].phase = EP_IDLE;
    }
    return EP_OK;
}

ep_result ep_advance(ep_session *s, uint64_t now)
{
    if (s == NULL) return EP_ERR_ARGUMENT;
    if (now > s->cycle) s->cycle = now;
    for (unsigned i = 0; i < 2; ++i)
        if ((active(s) & (1u << i)) != 0) advance_model(&s->models[i], s->cycle);
    return EP_OK;
}

static ep_result observe(ep_session *s, ep_event_kind kind, uint32_t value, uint64_t now)
{
    if (s == NULL) return EP_ERR_ARGUMENT;
    if (s->aborted) return EP_ERR_ABORTED;
    if (s->grant_pending) return EP_ERR_AUTHORIZED;
    if (s->event_count != 0 && now < s->last_event_cycle) return EP_ERR_WIRE_ORDER;
    if (s->event_count == UINT64_MAX || s->revision == UINT64_MAX) return EP_ERR_OVERFLOW;
    (void)ep_advance(s, now);
    ++s->event_count;
    ++s->revision;
    s->last_event_cycle = now;
    s->last_event_kind = kind;
    s->last_event_value = value;
    s->proposal_pending = false;
    return EP_OK;
}

ep_result ep_observe_start(ep_session *s, uint64_t now)
{
    ep_result r = observe(s, EP_EVENT_START, 0, now);
    if (r != EP_OK) return r;
    for (unsigned i = 0; i < 2; ++i) if ((active(s) & (1u << i)) != 0) {
        ep_model *m = &s->models[i];
        if (m->pending_ack) return EP_ERR_PHASE;
        m->phase = EP_ADDRESS;
    }
    return EP_OK;
}

ep_result ep_observe_byte(ep_session *s, uint32_t value, uint64_t now)
{
    if (value > UINT8_MAX) return EP_ERR_ARGUMENT;
    ep_result r = observe(s, EP_EVENT_BYTE, value, now);
    if (r != EP_OK) return r;
    for (unsigned i = 0; i < 2; ++i) if ((active(s) & (1u << i)) != 0) {
        ep_model *m = &s->models[i];
        if (m->pending_ack || (m->phase != EP_ADDRESS && m->phase != EP_OFFSET && m->phase != EP_DATA))
            return EP_ERR_PHASE;
        m->pending_ack = true;
        m->pending_byte = (uint8_t)value;
    }
    return EP_OK;
}

ep_result ep_observe_master_ack(ep_session *s, uint32_t bit, uint64_t now)
{
    if (bit > 1) return EP_ERR_ARGUMENT;
    ep_result r = observe(s, EP_EVENT_MASTER_ACK, bit, now);
    if (r != EP_OK) return r;
    for (unsigned i = 0; i < 2; ++i) if ((active(s) & (1u << i)) != 0) {
        ep_model *m = &s->models[i];
        if (m->phase != EP_MASTER_ACK) return EP_ERR_PHASE;
        m->pointer = (uint8_t)((m->pointer + 1u) & 15u);
        m->phase = bit == 0 ? EP_READ_DATA : EP_READ_STOP;
    }
    return EP_OK;
}

static bool same_write(ep_write a, ep_write b)
{
    return a.present == b.present && (!a.present || (a.address == b.address && a.value == b.value));
}

static bool same_state(const ep_model *a, const ep_model *b)
{
    return memcmp(a->memory, b->memory, EP_MEMORY_SIZE) == 0 && a->pointer == b->pointer &&
        a->phase == b->phase && same_write(a->write_buffer, b->write_buffer) &&
        a->programming == b->programming && a->deadline_valid == b->deadline_valid &&
        (!a->deadline_valid || a->busy_until == b->busy_until) && same_write(a->pending_write, b->pending_write);
}

ep_result ep_observe_stop(ep_session *s, uint64_t now)
{
    ep_result r = observe(s, EP_EVENT_STOP, 0, now);
    if (r != EP_OK) return r;
    for (unsigned i = 0; i < 2; ++i) if ((active(s) & (1u << i)) != 0) {
        ep_model *m = &s->models[i];
        if (m->pending_ack) return EP_ERR_PHASE;
        if (m->write_buffer.present) {
            if (i == 0) m->memory[m->write_buffer.address] = m->write_buffer.value;
            else {
                if (m->programming) return EP_ERR_PHASE;
                if (!s->busy_forever && now > UINT64_MAX - EP_WRITE_CLOCKS) return EP_ERR_OVERFLOW;
                m->pending_write = m->write_buffer;
                m->programming = true;
                m->deadline_valid = !s->busy_forever;
                m->busy_until = s->busy_forever ? 0 : now + EP_WRITE_CLOCKS;
            }
            m->write_buffer.present = false;
        }
        m->phase = EP_IDLE;
        advance_model(m, s->cycle);
    }
    if (s->enabled_mask == EP_MASK_PAIRED && !s->first_internal_valid &&
        !same_state(&s->models[0], &s->models[1])) {
        s->first_internal_valid = true;
        s->first_internal_event = s->event_count - 1;
        memcpy(s->first_internal_states, s->models, sizeof(s->models));
    }
    return EP_OK;
}

static ep_result response(const ep_model *m, ep_kind kind, uint8_t *value)
{
    if (kind == EP_ACK) {
        if (!m->pending_ack) return EP_ERR_PHASE;
        *value = m->phase == EP_ADDRESS ? (uint8_t)((m->pending_byte >> 1) != 0x50 || m->programming) : 0;
        return EP_OK;
    }
    if (kind != EP_READ || m->phase != EP_READ_DATA || m->pending_ack) return EP_ERR_PHASE;
    *value = m->memory[m->pointer];
    return EP_OK;
}

static ep_result candidates(ep_session *s, ep_kind kind, uint64_t now, uint8_t values[2])
{
    if (s->aborted) return EP_ERR_ABORTED;
    (void)ep_advance(s, now);
    for (unsigned i = 0; i < 2; ++i) if ((active(s) & (1u << i)) != 0) {
        ep_result r = response(&s->models[i], kind, &values[i]);
        if (r != EP_OK) return r;
    }
    return EP_OK;
}

ep_result ep_prepare(ep_session *s, ep_kind kind, uint64_t now, ep_proposal *out)
{
    if (s == NULL || out == NULL || (kind != EP_ACK && kind != EP_READ)) return EP_ERR_ARGUMENT;
    if (s->grant_pending) return EP_ERR_AUTHORIZED;
    uint8_t values[2] = {0, 0};
    ep_result r = candidates(s, kind, now, values);
    if (r != EP_OK) return r;
    if (s->serial == UINT64_MAX) return EP_ERR_OVERFLOW;
    ep_proposal p = {0};
    p.id = ++s->serial;
    p.revision = s->revision;
    p.event_index = s->event_count - 1;
    p.cycle = now;
    p.kind = kind;
    p.candidate_mask = active(s);
    memcpy(p.candidates, values, sizeof(values));
    p.divergent = p.candidate_mask == EP_MASK_PAIRED && values[0] != values[1];
    s->proposal = p;
    s->proposal_pending = true;
    if (p.divergent && !s->first_reply_valid) {
        s->first_reply = p;
        s->first_reply_valid = true;
    }
    *out = p;
    return EP_OK;
}

ep_result ep_authorize(ep_session *s, uint64_t proposal_id, ep_choice choice,
                       uint64_t now, ep_grant *out)
{
    if (s == NULL || out == NULL) return EP_ERR_ARGUMENT;
    if (!s->proposal_pending || s->grant_pending || proposal_id != s->proposal.id ||
        s->proposal.revision != s->revision) return EP_ERR_PROPOSAL;
    uint8_t values[2] = {0, 0};
    ep_result r = candidates(s, s->proposal.kind, now, values);
    if (r != EP_OK) return r;
    if (s->proposal.candidate_mask != active(s)) return EP_ERR_RESPONSE_CHANGED;
    for (unsigned i = 0; i < 2; ++i)
        if ((active(s) & (1u << i)) != 0 && values[i] != s->proposal.candidates[i])
            return EP_ERR_RESPONSE_CHANGED;
    if (s->selected != EP_NONE && choice != EP_NONE && choice != s->selected) return EP_ERR_CHOICE;
    if (s->serial == UINT64_MAX) return EP_ERR_OVERFLOW;
    if (s->proposal.divergent) {
        if (choice != EP_INSTANT && choice != EP_BUSY) return EP_ERR_CHOICE;
        s->selected = choice;
        s->retired_mask = (uint8_t)(s->enabled_mask & ~(uint8_t)choice);
    } else if (active(s) == EP_MASK_PAIRED) {
        if (choice != EP_NONE) return EP_ERR_CHOICE;
    } else if (choice != EP_NONE && (uint8_t)choice != active(s)) return EP_ERR_CHOICE;

    ep_grant g = {0};
    g.id = ++s->serial;
    g.revision = s->revision;
    g.proposal_id = proposal_id;
    g.kind = s->proposal.kind;
    g.value = values[(active(s) & EP_MASK_INSTANT) != 0 ? 0 : 1];
    g.basis = s->selected != EP_NONE ? EP_BASIS_SELECTED :
        (active(s) == EP_MASK_PAIRED ? EP_BASIS_AGREED : EP_BASIS_FIXED);
    g.cycle = now;
    for (unsigned i = 0; i < 2; ++i) if ((active(s) & (1u << i)) != 0) {
        const ep_model *m = &s->models[i];
        if (g.kind == EP_ACK && m->phase == EP_ADDRESS && (m->pending_byte >> 1) == 0x50 &&
            m->programming && m->deadline_valid && (!g.expires || m->busy_until < g.expires_at)) {
            g.expires = true;
            g.expires_at = m->busy_until;
        }
    }
    s->grant = g;
    s->grant_pending = true;
    *out = g;
    return EP_OK;
}

static ep_result launch(ep_model *m, ep_kind kind, uint8_t value)
{
    if (kind == EP_READ) { m->phase = EP_MASTER_ACK; return EP_OK; }
    if (value != 0) m->phase = EP_REJECTED;
    else if (m->phase == EP_ADDRESS) m->phase = (m->pending_byte & 1) != 0 ? EP_READ_DATA : EP_OFFSET;
    else if (m->phase == EP_OFFSET) {
        if (m->pending_byte >= EP_MEMORY_SIZE) return EP_ERR_ADDRESS;
        m->pointer = m->pending_byte;
        m->phase = EP_DATA;
    } else {
        m->write_buffer = (ep_write){true, m->pointer, m->pending_byte};
        m->phase = EP_WRITE_STOP;
    }
    m->pending_ack = false;
    m->pending_byte = 0;
    return EP_OK;
}

ep_result ep_mark_launched(ep_session *s, uint64_t grant_id, uint64_t now, uint64_t guard_cycles)
{
    if (s == NULL) return EP_ERR_ARGUMENT;
    if (!s->grant_pending || grant_id != s->grant.id || s->grant.revision != s->revision) return EP_ERR_GRANT;
    uint8_t values[2] = {0, 0};
    ep_result r = candidates(s, s->grant.kind, now, values);
    if (r != EP_OK) return r;
    for (unsigned i = 0; i < 2; ++i)
        if ((active(s) & (1u << i)) != 0 && values[i] != s->grant.value) return EP_ERR_RESPONSE_CHANGED;
    /* Subtraction avoids uint64 overflow while retaining >= boundary refusal. */
    if (s->grant.expires && (now >= s->grant.expires_at || guard_cycles >= s->grant.expires_at - now))
        return EP_ERR_EXPIRING;
    if (s->revision == UINT64_MAX) return EP_ERR_OVERFLOW;
    for (unsigned i = 0; i < 2; ++i) if ((active(s) & (1u << i)) != 0) {
        r = launch(&s->models[i], s->grant.kind, s->grant.value);
        if (r != EP_OK) return r;
    }
    s->grant_pending = s->proposal_pending = false;
    ++s->revision;
    return EP_OK;
}

ep_result ep_abort(ep_session *s, uint32_t reason, uint64_t now)
{
    if (s == NULL || reason == 0) return EP_ERR_ARGUMENT;
    if (s->aborted) return EP_ERR_ABORTED;
    if (s->event_count == UINT64_MAX) return EP_ERR_OVERFLOW;
    (void)ep_advance(s, now);
    ++s->event_count;
    s->last_event_kind = EP_EVENT_ABORT;
    s->last_event_value = 0;
    s->last_event_cycle = now;
    s->aborted = true;
    s->abort_reason = reason;
    s->proposal_pending = s->grant_pending = false;
    return EP_OK;
}

ep_result ep_snapshot(const ep_session *s, ep_session_snapshot *out)
{
    if (s == NULL || out == NULL) return EP_ERR_ARGUMENT;
    *out = *s;
    return EP_OK;
}

const char *ep_error_str(ep_result r)
{
    switch (r) {
    case EP_OK: return "ok";
    case EP_ERR_ARGUMENT: return "invalid argument";
    case EP_ERR_ABORTED: return "session aborted";
    case EP_ERR_AUTHORIZED: return "response already authorized";
    case EP_ERR_WIRE_ORDER: return "input observations out of wire order";
    case EP_ERR_PHASE: return "operation outside supported transfer phase";
    case EP_ERR_ADDRESS: return "word address exceeds sixteen bytes";
    case EP_ERR_PROPOSAL: return "proposal is not the current pending response";
    case EP_ERR_RESPONSE_CHANGED: return "timer or selected state changed response";
    case EP_ERR_CHOICE: return "invalid or retired personality choice";
    case EP_ERR_GRANT: return "grant consumed or not current";
    case EP_ERR_EXPIRING: return "response may expire before wire launch completes";
    case EP_ERR_OVERFLOW: return "cycle or identifier range exhausted";
    }
    return "unknown error";
}

const char *ep_phase_str(ep_phase phase)
{
    switch (phase) {
    case EP_IDLE: return "idle";
    case EP_ADDRESS: return "address";
    case EP_OFFSET: return "offset";
    case EP_DATA: return "data";
    case EP_WRITE_STOP: return "write_stop";
    case EP_READ_DATA: return "read";
    case EP_MASTER_ACK: return "master_ack";
    case EP_READ_STOP: return "read_stop";
    case EP_REJECTED: return "rejected";
    }
    return "invalid";
}
