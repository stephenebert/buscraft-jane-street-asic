#include "protocol_host.h"
#include "breakpoint_program.h"

static ph_host host;

int rtl_host_run(ph_hal hal)
{
    ph_init(&host, hal);
    return ph_reset(&host) && ph_load(&host, breakpoint_program, BP_WORD_COUNT) &&
           ph_start(&host) && ph_prearm(&host) && ph_breakpoint_demo(&host);
}

unsigned rtl_host_field(unsigned index)
{
    switch (index) {
    case 0: return host.error;
    case 1: return host.commands;
    case 2: return host.transfers;
    case 3: return host.held_phase;
    case 4: return host.resumed;
    case 5: return host.hold_released;
    case 6: return host.application_mismatch;
    case 7: return host.completion_before_release;
    case 8: return host.target_may_be_halted;
    default: return 0;
    }
}
