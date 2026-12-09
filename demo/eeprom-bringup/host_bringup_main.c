// SPDX-License-Identifier: Apache-2.0
// Adapted from the project EEPROM host: explicit log end marker and declared
// stopped-host control; portable model/transport and capture stay unchanged.
#include <inttypes.h>
#include <stdio.h>
#include "pico/stdlib.h"
#include "pico/stdio_usb.h"
#include "hardware/clocks.h"
#include "hardware/sync.h"
#include "host.h"
#include "capture.h"

#ifndef EEPROM_HOST_POLICY
#define EEPROM_HOST_POLICY 2
#endif
#ifndef EEPROM_HOST_MASK
#define EEPROM_HOST_MASK 3
#endif
#ifndef EEPROM_HOST_DECISION_US
#define EEPROM_HOST_DECISION_US 200
#endif

#ifndef EEPROM_HOST_STALL_US
#define EEPROM_HOST_STALL_US 0
#endif
static bool stalled;
static volatile uint32_t samples[CAP_WORDS];
static cap_t capture;
static eh_host host;
static struct { uint64_t cycle; uint32_t kind, value; } events[128];
static unsigned event_count;
static bool event_overflow;
static uint64_t h_now(void *ctx) { (void)ctx; return time_us_64(); }
static void h_delay(void *ctx,uint32_t us) { (void)ctx; busy_wait_us_32(us); }
static uint32_t h_read(void *ctx) { (void)ctx; return gpio_get_all(); }
static void h_write(void *ctx,uint32_t mask,uint32_t value) {
    (void)ctx; gpio_put_masked(mask,value);
}
static uint32_t h_available(void *ctx) { (void)ctx; return cap_available_words(&capture); }
static uint32_t h_word(void *ctx,uint32_t index) { (void)ctx; return samples[index]; }
static uint32_t h_loss(void *ctx) { (void)ctx; return cap_loss(&capture); }
static void h_event(void *ctx,uint32_t kind,uint64_t cycle,uint32_t value) {
    (void)ctx;
    if (event_count==128) { event_overflow=true; return; }
    events[event_count].cycle=cycle;events[event_count].kind=kind;events[event_count].value=value;
    ++event_count;
    if (EEPROM_HOST_STALL_US && !stalled && kind==EH_TRACE_PROPOSAL && (value & 1u)) {
        stalled=true;
        busy_wait_us_32(EEPROM_HOST_STALL_US); /* Deliberate loss of CPU service. */
    }
}
int main(void) {
    const uint32_t outputs=0x7ffu | EH_RESET | EH_TRIGGER;
    for (unsigned pin=0;pin<=22;++pin) { gpio_init(pin);gpio_disable_pulls(pin); }
    gpio_init(28); gpio_set_dir(28,GPIO_IN); gpio_disable_pulls(28); /* Probe tap only. */
    gpio_put_masked(outputs,0);
    gpio_set_dir_out_masked(outputs);
    if (!set_sys_clock_khz(120000,true) || clock_get_hz(clk_sys)!=CAP_SYS_HZ)
        for (;;) tight_loop_contents(); /* Reset stays asserted. */
    stdio_init_all();
    while (!stdio_usb_connected()) sleep_ms(10); /* Unarmed, reset held low. */
    while (getchar_timeout_us(100000)!='?') tight_loop_contents(); /* Nonarming identity query. */
    printf("EEPROM_HOST_PREPARATION policy=%u mask=%u decision_us=%u guard_cycles=%u "
           "sample_hz=%u physical_timing_verified=0 stall_us=%u profile=bringup-v1\n",
           EEPROM_HOST_POLICY,EEPROM_HOST_MASK,EEPROM_HOST_DECISION_US,
           EH_GUARD_CYCLES,CAP_SAMPLE_HZ,EEPROM_HOST_STALL_US);
    printf("Arm controller and recorder first; then send a to this host. Reset is low.\n");
    fflush(stdout);
    while (getchar_timeout_us(100000)!='a') tight_loop_contents();
    bool ok=cap_init(&capture,samples,CAP_WORDS,26,21) && cap_arm(&capture);
    eh_init(&host,(eh_hal){NULL,h_now,h_delay,h_read,h_write,h_available,h_word,h_loss,h_event},
            (ep_choice)EEPROM_HOST_POLICY,EEPROM_HOST_MASK,EEPROM_HOST_DECISION_US);
    if (!ok) host.error=EH_CAPTURE_LOSS;
    uint32_t irqs=save_and_disable_interrupts();
    if (ok) ok=eh_run(&host);
    gpio_put_masked(EH_RESET | EH_TRIGGER,0);
    cap_stop(&capture);
    restore_interrupts(irqs);
    printf("{\"role\":\"host\",\"transport_ok\":%s,\"error\":\"%s\","
           "\"model_error\":\"%s\",\"commands\":%"PRIu32",\"transfers\":%"PRIu32","
           "\"nacks\":%"PRIu32",\"decisions\":%"PRIu32",\"read_valid\":%s,"
           "\"read_byte\":%u,\"selected\":%u,\"elapsed_us\":%"PRIu64","
           "\"captured_words\":%"PRIu32",\"capture_loss\":%"PRIu32",\"event_overflow\":%s}\n",
           ok?"true":"false",eh_error_str(host.error),ep_error_str(host.model_error),
           host.commands,host.transfers,host.nacks,host.decisions,host.read_valid?"true":"false",
           host.last_read,(unsigned)host.session.selected,host.elapsed_us,
           cap_available_words(&capture),cap_loss(&capture),event_overflow?"true":"false");
    for (unsigned i=0;i<event_count;++i)
        printf("event kind=%"PRIu32" cycle=%"PRIu64" value=%"PRIu32"\n",
               events[i].kind,events[i].cycle,events[i].value);
    printf("END eeprom-host-v1 events=%u\n",event_count);
    fflush(stdout);
    for (;;) sleep_ms(1000); /* One invocation only; reboot to rearm. */
}
