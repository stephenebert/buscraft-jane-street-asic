#ifndef EEPROM_SESSION_H
#define EEPROM_SESSION_H

/* Fixed-size C port of experiments/eeprom_breakpoint.py's EEPROM session.
 * No allocation, logging, clocks or GPIO access occurs in this library.
 * Time is explicit 20 MHz core cycles relative to the caller's capture origin.
 * On any non-EP_OK result the host must stop output and abort the invocation.
 * Like the Python reference, errors may have advanced time or observations;
 * they never implicitly launch a reply or return a newly valid output token.
 * Tokens are consume-once identifiers scoped to this particular session object.
 */
#include <stdbool.h>
#include <stdint.h>

#define EP_MEMORY_SIZE 16u
#define EP_WRITE_CLOCKS UINT64_C(40000)
#define EP_MASK_INSTANT 1u
#define EP_MASK_BUSY 2u
#define EP_MASK_PAIRED 3u

typedef enum { EP_NONE = 0, EP_INSTANT = 1, EP_BUSY = 2 } ep_choice;
typedef enum { EP_ACK = 1, EP_READ = 2 } ep_kind;
typedef enum { EP_IDLE, EP_ADDRESS, EP_OFFSET, EP_DATA, EP_WRITE_STOP,
               EP_READ_DATA, EP_MASTER_ACK, EP_READ_STOP, EP_REJECTED } ep_phase;
typedef enum { EP_EVENT_NONE, EP_EVENT_START, EP_EVENT_BYTE,
               EP_EVENT_MASTER_ACK, EP_EVENT_STOP, EP_EVENT_ABORT } ep_event_kind;
typedef enum { EP_BASIS_AGREED, EP_BASIS_FIXED, EP_BASIS_SELECTED } ep_basis;
typedef enum {
    EP_OK = 0, EP_ERR_ARGUMENT, EP_ERR_ABORTED, EP_ERR_AUTHORIZED,
    EP_ERR_WIRE_ORDER, EP_ERR_PHASE, EP_ERR_ADDRESS,
    EP_ERR_PROPOSAL, EP_ERR_RESPONSE_CHANGED, EP_ERR_CHOICE,
    EP_ERR_GRANT, EP_ERR_EXPIRING, EP_ERR_OVERFLOW
} ep_result;

typedef struct { bool present; uint8_t address, value; } ep_write;
typedef struct {
    uint8_t memory[EP_MEMORY_SIZE];
    uint8_t pointer;
    ep_phase phase;
    ep_write write_buffer, pending_write;
    bool programming, deadline_valid, pending_ack;
    uint64_t busy_until;
    uint8_t pending_byte;
} ep_model;

typedef struct {
    uint64_t id, revision, event_index, cycle;
    ep_kind kind;
    uint8_t candidate_mask;
    uint8_t candidates[2]; /* index 0 = instant, index 1 = busy; mask validates */
    bool divergent;
} ep_proposal;

typedef struct {
    uint64_t id, revision, proposal_id, cycle;
    ep_kind kind;
    uint8_t value;
    ep_basis basis;
    bool expires;
    uint64_t expires_at;
} ep_grant;

typedef struct {
    ep_model models[2];
    uint8_t enabled_mask, retired_mask;
    ep_choice selected;
    bool busy_forever, aborted;
    uint32_t abort_reason;
    uint64_t cycle, revision, serial, event_count, last_event_cycle;
    ep_event_kind last_event_kind;
    uint32_t last_event_value;
    bool proposal_pending, grant_pending;
    ep_proposal proposal;
    ep_grant grant;
    bool first_reply_valid, first_internal_valid;
    ep_proposal first_reply;
    uint64_t first_internal_event;
    ep_model first_internal_states[2];
} ep_session;

typedef ep_session ep_session_snapshot;

/* Enabled masks: 1 instant, 2 busy, 3 paired. Init starts a fresh invocation. */
ep_result ep_init(ep_session *s, uint8_t enabled_mask, bool busy_forever, uint32_t initial);
ep_result ep_advance(ep_session *s, uint64_t now);
ep_result ep_observe_start(ep_session *s, uint64_t now);
ep_result ep_observe_byte(ep_session *s, uint32_t value, uint64_t now);
ep_result ep_observe_master_ack(ep_session *s, uint32_t bit, uint64_t now);
ep_result ep_observe_stop(ep_session *s, uint64_t physical_stop_cycle);
ep_result ep_prepare(ep_session *s, ep_kind kind, uint64_t now, ep_proposal *out);
ep_result ep_authorize(ep_session *s, uint64_t proposal_id, ep_choice choice,
                       uint64_t now, ep_grant *out);
/* Call after staging and immediately before releasing the retained wire hold.
 * guard_cycles covers the caller's remaining physical response-launch window.
 * Tests use 256 to match the Python reference; hardware guards need review.
 */
ep_result ep_mark_launched(ep_session *s, uint64_t grant_id,
                           uint64_t now, uint64_t guard_cycles);
ep_result ep_abort(ep_session *s, uint32_t nonzero_reason, uint64_t now);
ep_result ep_snapshot(const ep_session *s, ep_session_snapshot *out);
const char *ep_error_str(ep_result result);
const char *ep_phase_str(ep_phase phase);

#endif
