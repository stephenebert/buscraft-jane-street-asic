/* Native differential-test transport only; not part of the Pico armed path. */
#include "eeprom_session.h"
#include <inttypes.h>
#include <stdio.h>
#include <string.h>

static const char *names[2] = {"instant", "busy"};
static const char *boolean(bool value) { return value ? "true" : "false"; }
static const char *kind(ep_kind value) { return value == EP_ACK ? "ack" : "read"; }

static void write_pair(ep_write pair)
{
    if (pair.present) printf("[%u,%u]", pair.address, pair.value);
    else printf("null");
}

static void models(const ep_model states[2], unsigned mask)
{
    bool comma = false;
    printf("[");
    for (unsigned i = 0; i < 2; ++i) if ((mask & (1u << i)) != 0) {
        const ep_model *m = &states[i];
        printf("%s[\"%s\",{\"memory\":[", comma ? "," : "", names[i]);
        comma = true;
        for (unsigned j = 0; j < EP_MEMORY_SIZE; ++j) printf("%s%u", j ? "," : "", m->memory[j]);
        printf("],\"pointer\":%u,\"phase\":\"%s\",\"write_buffer\":", m->pointer, ep_phase_str(m->phase));
        write_pair(m->write_buffer);
        printf(",\"programming\":%s,\"busy_until\":", boolean(m->programming));
        if (m->deadline_valid) printf("%" PRIu64, m->busy_until); else printf("null");
        printf(",\"pending_write\":");
        write_pair(m->pending_write);
        printf("}]");
    }
    printf("]");
}

static void proposal(const ep_proposal *p)
{
    printf("{\"identifier\":%" PRIu64 ",\"revision\":%" PRIu64 ",\"event_index\":%" PRIu64
           ",\"kind\":\"%s\",\"cycle\":%" PRIu64 ",\"divergent\":%s,\"candidates\":[",
           p->id, p->revision, p->event_index, kind(p->kind), p->cycle, boolean(p->divergent));
    bool comma = false;
    for (unsigned i = 0; i < 2; ++i) if ((p->candidate_mask & (1u << i)) != 0) {
        printf("%s[\"%s\",%u]", comma ? "," : "", names[i], p->candidates[i]);
        comma = true;
    }
    printf("]}");
}

static void grant(const ep_grant *g)
{
    const char *basis = g->basis == EP_BASIS_SELECTED ? "selected" :
        (g->basis == EP_BASIS_FIXED ? "fixed" : "agreed");
    printf("{\"identifier\":%" PRIu64 ",\"revision\":%" PRIu64 ",\"proposal_id\":%" PRIu64
           ",\"kind\":\"%s\",\"cycle\":%" PRIu64 ",\"value\":%u,\"basis\":\"%s\",\"expires_at\":",
           g->id, g->revision, g->proposal_id, kind(g->kind), g->cycle, g->value, basis);
    if (g->expires) printf("%" PRIu64, g->expires_at); else printf("null");
    printf("}");
}

static void snapshot(const ep_session *session, ep_result result)
{
    ep_session_snapshot s;
    (void)ep_snapshot(session, &s);
    printf("{\"result\":%d,\"error\":\"%s\",\"state\":{\"cycle\":%" PRIu64
           ",\"revision\":%" PRIu64 ",\"serial\":%" PRIu64 ",\"event_count\":%" PRIu64
           ",\"aborted\":%s,\"abort_reason\":", (int)result, ep_error_str(result), s.cycle,
           s.revision, s.serial, s.event_count, boolean(s.aborted));
    if (s.aborted) printf("%u", s.abort_reason); else printf("null");
    printf(",\"selected\":");
    if (s.selected == EP_NONE) printf("null"); else printf("\"%s\"", names[s.selected == EP_INSTANT ? 0 : 1]);
    printf(",\"retired\":[");
    bool comma = false;
    for (unsigned i = 0; i < 2; ++i) if ((s.retired_mask & (1u << i)) != 0) {
        printf("%s\"%s\"", comma ? "," : "", names[i]); comma = true;
    }
    printf("],\"last_event\":");
    if (s.event_count == 0) printf("null");
    else {
        const char *events[] = {"none", "start", "byte", "master_ack", "stop", "abort"};
        printf("{\"kind\":\"%s\",\"cycle\":%" PRIu64 ",\"value\":", events[s.last_event_kind], s.last_event_cycle);
        if (s.last_event_kind == EP_EVENT_BYTE || s.last_event_kind == EP_EVENT_MASTER_ACK)
            printf("%u", s.last_event_value);
        else printf("null");
        printf("}");
    }
    printf(",\"models\":"); models(s.models, s.enabled_mask);
    printf(",\"proposal\":"); if (s.proposal_pending) proposal(&s.proposal); else printf("null");
    printf(",\"grant\":"); if (s.grant_pending) grant(&s.grant); else printf("null");
    printf(",\"first_reply\":"); if (s.first_reply_valid) proposal(&s.first_reply); else printf("null");
    printf(",\"first_internal\":");
    if (s.first_internal_valid) {
        printf("{\"event_index\":%" PRIu64 ",\"models\":", s.first_internal_event);
        models(s.first_internal_states, s.enabled_mask); printf("}");
    } else printf("null");
    printf("}}\n");
    fflush(stdout);
}

int main(void)
{
    ep_session s = {0};
    ep_proposal p;
    ep_grant g;
    char line[256], operation[24];
    while (fgets(line, sizeof(line), stdin) != NULL) {
        uint64_t a = 0, b = 0, c = 0;
        int fields = sscanf(line, "%23s %" SCNu64 " %" SCNu64 " %" SCNu64, operation, &a, &b, &c);
        ep_result r;
        if (fields < 1) return 2;
        if (strcmp(operation, "INIT") == 0 && fields == 4) r = ep_init(&s, (uint8_t)a, b != 0, (uint32_t)c);
        else if (strcmp(operation, "START") == 0 && fields == 2) r = ep_observe_start(&s, a);
        else if (strcmp(operation, "BYTE") == 0 && fields == 3) r = ep_observe_byte(&s, (uint32_t)a, b);
        else if (strcmp(operation, "MASTER") == 0 && fields == 3) r = ep_observe_master_ack(&s, (uint32_t)a, b);
        else if (strcmp(operation, "STOP") == 0 && fields == 2) r = ep_observe_stop(&s, a);
        else if (strcmp(operation, "PREP") == 0 && fields == 3) r = ep_prepare(&s, (ep_kind)a, b, &p);
        else if (strcmp(operation, "AUTH") == 0 && fields == 4) r = ep_authorize(&s, a, (ep_choice)b, c, &g);
        else if (strcmp(operation, "LAUNCH") == 0 && fields == 4) r = ep_mark_launched(&s, a, b, c);
        else if (strcmp(operation, "ADV") == 0 && fields == 2) r = ep_advance(&s, a);
        else if (strcmp(operation, "ABORT") == 0 && fields == 3) r = ep_abort(&s, (uint32_t)a, b);
        else if (strcmp(operation, "SNAP") == 0 && fields == 1) r = EP_OK;
        else return 2;
        snapshot(&s, r);
    }
    return ferror(stdin) ? 2 : 0;
}
