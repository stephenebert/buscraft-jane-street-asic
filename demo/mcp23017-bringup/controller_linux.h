// SPDX-License-Identifier: GPL-2.0-only
#ifndef MCP23017_CONTROLLER_LINUX_H
#define MCP23017_CONTROLLER_LINUX_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum { MCP_CONTROLLER_MAX_READS = 8, MCP_CONTROLLER_DUMP_BYTES = 128 };
typedef enum {
    MCP_CONTROLLER_OK = 0,
    MCP_CONTROLLER_ARGUMENT = 1,
    MCP_CONTROLLER_INITIAL_IRQ = 2,
    MCP_CONTROLLER_TRANSPORT = 3,
    MCP_CONTROLLER_IRQ_SAMPLE = 4,
    MCP_CONTROLLER_LOCK = 5,
    MCP_CONTROLLER_INTERNAL = 6,
    MCP_CONTROLLER_READ_LIMIT = 7
} mcp_controller_error;

typedef struct {
    void *context;
    /* Return zero only after successful pointer write, repeated-start two-byte
     * read and STOP. Data order is Port A, Port B. Never synthesize success.
     * This callback must impose a finite deadline and release on failure. */
    int (*read16)(void *context, uint8_t physical_register, uint8_t bytes[2]);
    /* Sample the physical active-low IRQ input: return 1 if low, 0 if high,
     * negative on unavailable/invalid evidence. It is not a model query. */
    int (*irq_pending)(void *context);
} mcp_controller_hal;

typedef struct {
    uint8_t physical_register;
    uint8_t phase; /* 1 = diagnostic dump, 2 = unchanged IRQ handler */
    uint8_t bytes[2];
    int transport_result;
    int irq_before, irq_after;
    bool complete;
} mcp_controller_read;

typedef struct {
    bool fixed, dump, event_expected, complete;
    mcp_controller_error error;
    unsigned delivered, read_count;
    int initial_irq, after_dump_irq, final_irq;
    int lock_held[3], lock_acquisitions[3], lock_releases[3];
    size_t dump_count;
    char dump_bytes[MCP_CONTROLLER_DUMP_BYTES];
    mcp_controller_read reads[MCP_CONTROLLER_MAX_READS];
} mcp_controller_result;

/* One invocation at a time. Exact pinned Linux functions run unchanged;
 * callbacks, fixed configuration/cache, serial scheduling and lock accounting
 * are a bounded port, not the Linux kernel or a concurrent IRQ scheduler.
 * Event injection/configuration must finish on the host before this call. */
bool mcp_controller_run(const mcp_controller_hal *hal, bool fixed, bool dump,
                        bool event_expected, mcp_controller_result *result);
const char *mcp_controller_error_name(mcp_controller_error error);
#endif
