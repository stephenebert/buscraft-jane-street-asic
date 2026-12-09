#include "host.h"
static eh_host host;
int fixture_run(eh_hal hal, unsigned policy, unsigned mask, unsigned delay) {
    eh_init(&host,hal,(ep_choice)policy,(uint8_t)mask,delay);
    return eh_run(&host);
}
uint64_t fixture_field(unsigned n) {
    switch (n) {
    case 0:return host.error;case 1:return host.model_error;case 2:return host.commands;
    case 3:return host.transfers;case 4:return host.nacks;case 5:return host.decisions;
    case 6:return host.read_valid;case 7:return host.last_read;case 8:return host.elapsed_us;
    case 9:return host.session.selected;case 10:return host.session.models[0].memory[3];
    case 11:return host.session.models[1].memory[3];case 12:return host.samples;
    default:return UINT64_MAX;
    }
}
