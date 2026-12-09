#ifndef MCP23017_HOST_H
#define MCP23017_HOST_H
#include "effect_session.h"
#define MH_REQUEST (1u<<8)
#define MH_ACK (1u<<11)
#define MH_RESET (1u<<20)
#define MH_TRIGGER (1u<<21)
#define MH_DONE (1u<<22)
#define MH_POLICY (1u<<28)
#define MH_STAGE_US 10000u
#define MH_CAPTURE_WORDS 20000u
#define MH_GUARD_CYCLES 2400u
/* CAP2 completed DMA words: sixteen chronological SDA/SCL pairs, LSB first.
 * Capture time is sample-index time, not CPU notice time. 20MHz is a declared
 * calibrated-board prerequisite; digital bridge costs are not MCU timings. */
typedef struct {
 void *context;
 uint64_t (*now_us)(void *);
 void (*delay_us)(void *,uint32_t);
 uint32_t (*read_gpio)(void *);
 void (*write_gpio)(void *,uint32_t,uint32_t);
 uint32_t (*available)(void *);
 uint32_t (*word)(void *,uint32_t);
 uint32_t (*capture_loss)(void *);
 void (*event)(void *,uint32_t,uint64_t,uint32_t);
} mh_hal;
typedef enum { MH_OK,MH_ARGUMENT,MH_TIMEOUT,MH_ACK_TIMEOUT,MH_ACK_DESYNC,MH_CORE_FAULT,
 MH_LOADER_ERROR,MH_CAPTURE_LOSS,MH_BOUNDARY_ORDER,MH_SESSION,MH_SHAPE,MH_UNEXPECTED_DONE } mh_error;
enum { MH_TRACE_START=1,MH_TRACE_STOP,MH_TRACE_BYTE,MH_TRACE_PROPOSAL,MH_TRACE_GRANT,
 MH_TRACE_LAUNCH,MH_TRACE_MASTER_ACK,MH_TRACE_ABORT,MH_TRACE_COMMIT,MH_TRACE_INPUT,MH_TRACE_DONE };
typedef struct {uint32_t kind;uint64_t cycle;} mh_boundary;
typedef struct {
 mh_hal hal; me_session session; uint8_t policy,model_mask; uint32_t decision_us,stall_us;
 bool stale_control,input_event,request,triggered; mh_error error;me_error model_error;
 uint64_t deadline,started_us,elapsed_us;uint32_t commands,transfers,decisions,samples,scanned_words,commits;
 uint8_t previous_pads;mh_boundary queue[16];uint32_t queue_read,queue_write;
} mh_host;
void mh_init(mh_host *,mh_hal,uint8_t,uint8_t,uint32_t,bool,bool,uint32_t);
bool mh_run(mh_host *);
const char *mh_error_str(mh_error);
#endif
