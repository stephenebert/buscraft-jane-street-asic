#ifndef EEPROM_PICO_HOST_H
#define EEPROM_PICO_HOST_H
#include <stdbool.h>
#include <stdint.h>
#include "eeprom_session.h"

#define EH_REQUEST (1u << 8)
#define EH_ACK (1u << 11)
#define EH_RESET (1u << 20)
#define EH_TRIGGER (1u << 21)
#define EH_DONE (1u << 22)
#define EH_GUARD_CYCLES 4000u
#define EH_CAPTURE_WORDS 20000u
#define EH_STAGE_US 10000u

/* Capture words contain sixteen chronological two-bit SDA/SCL samples,
 * earliest sample in bits1:0. available() returns ONLY completed DMA words.
 * Native RTL tests supply explicit digital costs, not emulated MCU cycles. */
typedef struct {
    void *context;
    uint64_t (*now_us)(void *);
    void (*delay_us)(void *, uint32_t);
    uint32_t (*read_gpio)(void *);
    void (*write_gpio)(void *, uint32_t mask, uint32_t value);
    uint32_t (*available)(void *);
    uint32_t (*word)(void *, uint32_t index);
    uint32_t (*capture_loss)(void *);
    void (*event)(void *, uint32_t kind, uint64_t cycle, uint32_t value);
} eh_hal;

typedef enum {
    EH_OK, EH_ARGUMENT, EH_TIMEOUT, EH_ACK_TIMEOUT, EH_ACK_DESYNC,
    EH_CORE_FAULT, EH_LOADER_ERROR, EH_CAPTURE_LOSS, EH_BOUNDARY_ORDER,
    EH_SESSION, EH_SHAPE, EH_UNEXPECTED_DONE
} eh_error;
enum { EH_TRACE_START=1, EH_TRACE_STOP, EH_TRACE_BYTE, EH_TRACE_PROPOSAL,
       EH_TRACE_GRANT, EH_TRACE_LAUNCH, EH_TRACE_MASTER_ACK, EH_TRACE_ABORT };

typedef struct { uint32_t kind; uint64_t cycle; } eh_boundary;
typedef struct {
    eh_hal hal;
    ep_session session;
    ep_choice policy;
    uint8_t model_mask;
    uint32_t decision_us;
    eh_error error;
    ep_result model_error;
    bool request, triggered, read_valid;
    uint8_t last_read;
    uint64_t deadline, started_us, elapsed_us;
    uint32_t commands, transfers, nacks, decisions, samples, scanned_words;
    uint8_t previous_pads;
    eh_boundary queue[16];
    uint32_t queue_read, queue_write;
} eh_host;

void eh_init(eh_host *, eh_hal, ep_choice, uint8_t model_mask, uint32_t decision_us);
bool eh_run(eh_host *);
const char *eh_error_str(eh_error);
#endif
