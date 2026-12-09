#ifndef MCP_EFFECT_SESSION_H
#define MCP_EFFECT_SESSION_H
#include <stdbool.h>
#include <stdint.h>
enum { ME_CLEAR=1, ME_PRESERVE=2, ME_PAIRED=3, ME_HOLD_CYCLES=8192 };
typedef enum { ME_OK,ME_ARGUMENT,ME_ORDER,ME_STALE,ME_EXPIRED,ME_EARLY,ME_DATA,ME_ABORTED } me_error;
typedef struct { uint8_t response; bool before,after; uint32_t consumed; uint8_t reg,index; } me_effect;
typedef struct { uint32_t id,generation; uint64_t cycle,expires; me_effect effects[2]; bool divergent; } me_proposal;
typedef struct { uint32_t id,proposal_id,generation; uint64_t expires; uint8_t choice; me_effect effect; } me_grant;
typedef struct {
 uint8_t mask,selected,gpio,capture,reg,index,bits,observed; bool pending,reading,launched,committed,aborted;
 uint32_t generation,pending_event,serial; uint64_t time,launch_cycle,last_bit_cycle;
 me_proposal proposal; me_grant grant;
} me_session;
me_error me_init(me_session *,uint8_t);
me_error me_input(me_session *,uint8_t,uint64_t);
me_error me_begin(me_session *,uint8_t,uint64_t);
me_error me_prepare(me_session *,uint64_t,me_proposal *);
me_error me_authorize(me_session *,uint32_t,uint8_t,uint64_t,me_grant *);
me_error me_launch(me_session *,uint32_t,uint64_t,uint32_t);
me_error me_bit(me_session *,uint8_t,uint64_t);
me_error me_commit(me_session *,uint64_t);
me_error me_finish(me_session *,uint64_t);
const char *me_error_str(me_error);
#endif
