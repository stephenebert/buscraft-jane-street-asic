#ifndef DEMO_PROTOCOL_HOST_H
#define DEMO_PROTOCOL_HOST_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define PH_REQUEST (1u << 8)
#define PH_ACK (1u << 11)
#define PH_RESET (1u << 20)
#define PH_TRIGGER (1u << 21)
#define PH_COMPLETE (1u << 22)
#define PH_RUNNING 0x10u
#define PH_EVENT 0x20u
#define PH_FAULT 0x40u
#define PH_LOADER_ERROR 0x80u
#define PH_STAGE_US 40000u

typedef struct {
    void *context;
    uint64_t (*now_us)(void *);
    void (*delay_us)(void *, uint32_t);
    uint32_t (*read_gpio)(void *);
    void (*write_gpio)(void *, uint32_t mask, uint32_t value);
} ph_hal;

typedef enum {
    PH_OK, PH_ACK_TIMEOUT, PH_ACK_DESYNC, PH_ENGINE_FAULT,
    PH_COMMAND_REJECTED, PH_STATUS_TIMEOUT, PH_STAGE_TIMEOUT,
    PH_NOT_PAUSED, PH_SWD_ACK, PH_SWD_PARITY, PH_IDENTITY,
    PH_POWER_TIMEOUT, PH_HALT_TIMEOUT, PH_RESUME_TIMEOUT,
    PH_WITNESS, PH_COMPLETION, PH_ARGUMENT
} ph_error;

typedef struct {
    ph_hal hal;
    bool request;
    ph_error error;
    uint64_t stage_deadline;
    uint32_t commands, transfers, waits;
    uint32_t idcode, device_id, held_phase;
    bool target_may_be_halted, resumed, hold_released;
    bool application_checked, application_mismatch, completion_before_release;
} ph_host;

void ph_init(ph_host *, ph_hal);
bool ph_reset(ph_host *);
bool ph_abort(ph_host *, ph_error);
bool ph_command(ph_host *, uint8_t command, uint8_t data);
bool ph_load(ph_host *, const uint16_t *, size_t words);
bool ph_start(ph_host *);
bool ph_wait_pause(ph_host *, uint32_t timeout_us);
bool ph_swd_transfer(ph_host *, bool ap, bool read, uint8_t address,
                     uint32_t *value);
bool ph_read_word(ph_host *, uint32_t address, uint32_t *value);
bool ph_write_word(ph_host *, uint32_t address, uint32_t value);
bool ph_prearm(ph_host *);
bool ph_breakpoint_demo(ph_host *);
const char *ph_error_name(ph_error);

#endif
