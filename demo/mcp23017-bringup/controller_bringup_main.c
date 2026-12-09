// SPDX-License-Identifier: GPL-2.0-only
/* One-shot Pico wrapper for unchanged Linux excerpts and an explicit HAL.
 * This is a bounded source port, not a Linux kernel or a full device driver.
 */
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include "hardware/clocks.h"
#include "hardware/gpio.h"
#include "hardware/i2c.h"
#include "hardware/regs/i2c.h"
#include "hardware/sync.h"
#include "pico/stdlib.h"
#include "pico/stdio_usb.h"
#include "controller_linux.h"

#ifndef MCP_CONTROLLER_FIXED
#define MCP_CONTROLLER_FIXED 0
#endif
#ifndef MCP_CONTROLLER_DUMP
#define MCP_CONTROLLER_DUMP 1
#endif
#ifndef MCP_CONTROLLER_EVENT
#define MCP_CONTROLLER_EVENT 1
#endif
#if (MCP_CONTROLLER_FIXED != 0 && MCP_CONTROLLER_FIXED != 1) || \
    (MCP_CONTROLLER_DUMP != 0 && MCP_CONTROLLER_DUMP != 1) || \
    (MCP_CONTROLLER_EVENT != 0 && MCP_CONTROLLER_EVENT != 1)
#error "MCP controller options must each be 0 or 1"
#endif

enum {
    TRIGGER_PIN=2, DONE_PIN=3, SDA_PIN=4, SCL_PIN=5, IRQ_PIN=6,
    ADDRESS=0x20, BUS_HZ=100000, SYSTEM_KHZ=120000,
    IO_BUDGET_US=13000, CASE_BUDGET_US=14000,
    INTER_TRANSFER_GAP_US=100, TRIGGER_WINDOW_US=30000000
};
typedef struct {
    uint8_t reg, bytes[2];
    bool pointer_called, read_called, stop_seen;
    int pointer_ret, read_ret;
    uint64_t begin_us, end_us;
} io_record;
static struct {
    uint64_t start_us, deadline_us, last_stop_us;
    unsigned count;
    const char *terminal;
    io_record io[MCP_CONTROLLER_MAX_READS];
} transport;
static mcp_controller_result workload;

static bool before(uint64_t deadline) { return time_us_64()<deadline; }
static void release_bus(void) {
    gpio_set_dir(SDA_PIN,GPIO_IN); gpio_set_dir(SCL_PIN,GPIO_IN);
    gpio_set_function(SDA_PIN,GPIO_FUNC_SIO); gpio_set_function(SCL_PIN,GPIO_FUNC_SIO);
    gpio_disable_pulls(SDA_PIN); gpio_disable_pulls(SCL_PIN);
    i2c_deinit(i2c0); /* Reset peripheral without waiting for a stuck transaction. */
}
static void safe_init(void) {
    gpio_init(TRIGGER_PIN); gpio_set_dir(TRIGGER_PIN,GPIO_IN); gpio_pull_down(TRIGGER_PIN);
    gpio_init(DONE_PIN); gpio_put(DONE_PIN,0); gpio_set_dir(DONE_PIN,GPIO_OUT);
    gpio_init(IRQ_PIN); gpio_set_dir(IRQ_PIN,GPIO_IN); gpio_disable_pulls(IRQ_PIN);
    gpio_init(SDA_PIN); gpio_init(SCL_PIN); release_bus();
}
static bool wait_stop(uint64_t deadline) {
    for (;;) {
        if (i2c_get_hw(i2c0)->raw_intr_stat & I2C_IC_RAW_INTR_STAT_STOP_DET_BITS) {
            (void)i2c_get_hw(i2c0)->clr_stop_det; return true;
        }
        if (!before(deadline)) return false;
        tight_loop_contents();
    }
}
static int board_irq(void *context) { (void)context; return gpio_get(IRQ_PIN) ? 0 : 1; }
static int board_read16(void *context,uint8_t reg,uint8_t bytes[2]) {
    (void)context;
    if (transport.count==MCP_CONTROLLER_MAX_READS) { transport.terminal="read_limit"; return -1; }
    io_record *r=&transport.io[transport.count++];
    r->reg=reg; r->begin_us=time_us_64()-transport.start_us;
    /* Explicit board-fixture gap gives the host time to re-arm its frontend.
     * It changes timing around unchanged helpers, not their register choices. */
    if (transport.last_stop_us) {
        uint64_t ready=transport.last_stop_us+INTER_TRANSFER_GAP_US;
        if (ready>=transport.deadline_us) { transport.terminal="gap_deadline"; return -1; }
        if (before(ready)) busy_wait_until(from_us_since_boot(ready));
    }
    if (!before(transport.deadline_us)) { transport.terminal="pointer_deadline"; return -1; }
    if (!gpio_get(SDA_PIN) || !gpio_get(SCL_PIN)) { transport.terminal="bus_not_idle"; return -1; }
    (void)i2c_get_hw(i2c0)->clr_stop_det;
    r->pointer_called=true;
    r->pointer_ret=i2c_write_blocking_until(i2c0,ADDRESS,&reg,1,true,
                                            from_us_since_boot(transport.deadline_us));
    if (r->pointer_ret!=1) { transport.terminal="pointer_failed"; goto failed; }
    if (!before(transport.deadline_us)) { transport.terminal="read_deadline"; goto failed; }
    /* SDK has an untimed TX-space wait. The single-core, interrupt-disabled
     * read queues exactly two commands; no other writer exists, and reserving
     * at least two FIFO entries here bounds both waits without assuming drain. */
    if (i2c_get_write_available(i2c0)<2) { transport.terminal="read_fifo_not_available"; goto failed; }
    r->read_called=true;
    r->read_ret=i2c_read_blocking_until(i2c0,ADDRESS,r->bytes,2,false,
                                        from_us_since_boot(transport.deadline_us));
    if (r->read_ret==PICO_ERROR_TIMEOUT) { transport.terminal="read_timeout"; goto failed; }
    r->stop_seen=wait_stop(transport.deadline_us);
    if (!r->stop_seen) { transport.terminal="stop_deadline"; goto failed; }
    if (r->read_ret!=2) { transport.terminal="read_failed"; goto failed; }
    transport.last_stop_us=time_us_64(); r->end_us=transport.last_stop_us-transport.start_us;
    bytes[0]=r->bytes[0]; bytes[1]=r->bytes[1]; transport.terminal="completed_read";
    return 0;
failed:
    r->end_us=time_us_64()-transport.start_us;
    return -1;
}
static bool wait_trigger(uint64_t deadline) {
    bool saw_low=!gpio_get(TRIGGER_PIN);
    while (before(deadline)) {
        bool high=gpio_get(TRIGGER_PIN);
        if (!high) saw_low=true; else if (saw_low) return true;
        tight_loop_contents();
    }
    return false;
}
static void print_workload(void) {
    printf("{\"role\":\"controller\",\"fixed\":%u,\"dump\":%u,\"event_expected\":%u,"
           "\"workload_complete\":%s,\"workload_error\":\"%s\",\"delivered\":%u,"
           "\"initial_irq\":%d,\"after_dump_irq\":%d,\"final_irq\":%d,\"reads\":[",
           MCP_CONTROLLER_FIXED,MCP_CONTROLLER_DUMP,MCP_CONTROLLER_EVENT,
           workload.complete?"true":"false",mcp_controller_error_name(workload.error),
           workload.delivered,workload.initial_irq,workload.after_dump_irq,workload.final_irq);
    for (unsigned i=0;i<workload.read_count;++i) {
        const mcp_controller_read *r=&workload.reads[i];
        if (i) putchar(',');
        printf("{\"register\":%u,\"phase\":%u,\"bytes\":[%u,%u],\"complete\":%s,"
               "\"transport_result\":%d,\"irq_before\":%d,\"irq_after\":%d}",r->physical_register,
               r->phase,r->bytes[0],r->bytes[1],r->complete?"true":"false",r->transport_result,r->irq_before,r->irq_after);
    }
    printf("],\"dump_hex\":\"");
    for (size_t i=0;i<workload.dump_count;++i) printf("%02x",(unsigned char)workload.dump_bytes[i]);
    printf("\",\"lock_held\":[%d,%d,%d],\"lock_acquisitions\":[%d,%d,%d],\"lock_releases\":[%d,%d,%d]}\n",
           workload.lock_held[0],workload.lock_held[1],workload.lock_held[2],
           workload.lock_acquisitions[0],workload.lock_acquisitions[1],workload.lock_acquisitions[2],
           workload.lock_releases[0],workload.lock_releases[1],workload.lock_releases[2]);
}
int main(void) {
    safe_init();
    if (!set_sys_clock_khz(SYSTEM_KHZ,true)) for (;;) tight_loop_contents();
    stdio_init_all();
    while (!stdio_usb_connected()) sleep_ms(10);
    while (getchar_timeout_us(100000)!='?') tight_loop_contents();
    printf("MCP23017_CONTROLLER fixed=%u dump=%u event=%u clk_sys=%lu bus_hz=%u "
           "trigger=GP2 done=GP3 sda=GP4 scl=GP5 irq=GP6 io_budget_us=%u "
           "case_budget_us=%u inter_transfer_gap_us=%u source_port=1 full_linux=0\nARM: send a\n",
           MCP_CONTROLLER_FIXED,MCP_CONTROLLER_DUMP,MCP_CONTROLLER_EVENT,
           (unsigned long)clock_get_hz(clk_sys),BUS_HZ,IO_BUDGET_US,CASE_BUDGET_US,INTER_TRANSFER_GAP_US);
    while (getchar_timeout_us(100000)!='a') tight_loop_contents();
    unsigned actual_baud=i2c_init(i2c0,BUS_HZ);
    gpio_set_function(SDA_PIN,GPIO_FUNC_I2C); gpio_set_function(SCL_PIN,GPIO_FUNC_I2C);
    gpio_disable_pulls(SDA_PIN); gpio_disable_pulls(SCL_PIN);
    printf("READY mcp23017-controller actual_baud=%u; observe GP2 LOW then HIGH within 30s\n",actual_baud);
    stdio_flush();
    /* No USB or logging during this bounded, core0-only trial. */
    uint32_t saved=save_and_disable_interrupts();
    uint64_t armed=time_us_64();
    bool trigger_seen=wait_trigger(armed+TRIGGER_WINDOW_US);
    transport.start_us=time_us_64(); transport.deadline_us=transport.start_us+IO_BUDGET_US;
    transport.terminal="trigger_timeout";
    if (trigger_seen) {
        mcp_controller_hal hal={NULL,board_read16,board_irq};
        (void)mcp_controller_run(&hal,MCP_CONTROLLER_FIXED,MCP_CONTROLLER_DUMP,MCP_CONTROLLER_EVENT,&workload);
    }
    release_bus();
    uint64_t release_us=time_us_64()-transport.start_us;
    uint32_t levels=(gpio_get_all()>>SDA_PIN)&3;
    gpio_put(DONE_PIN,1); /* Completion, including error; never a success flag. */
    uint64_t done_us=time_us_64()-transport.start_us;
    restore_interrupts(saved);
    print_workload();
    printf("{\"role\":\"controller_transport\",\"trigger_seen\":%s,\"trigger_wait_us\":%"PRIu64","
           "\"release_elapsed_us\":%"PRIu64",\"done_elapsed_us\":%"PRIu64",\"case_budget_ok\":%s,"
           "\"released_levels_sda_bit0_scl_bit1\":%lu,\"terminal_phase\":\"%s\",\"io\":[",
           trigger_seen?"true":"false",transport.start_us-armed,release_us,done_us,
           trigger_seen && done_us<=CASE_BUDGET_US?"true":"false",(unsigned long)levels,transport.terminal);
    for (unsigned i=0;i<transport.count;++i) {
        const io_record *r=&transport.io[i]; if (i) putchar(',');
        printf("{\"register\":%u,\"pointer_called\":%s,\"pointer_ret\":%d,\"read_called\":%s,"
               "\"read_ret\":%d,\"stop_seen\":%s,\"bytes\":[%u,%u],\"begin_us\":%"PRIu64",\"end_us\":%"PRIu64"}",
               r->reg,r->pointer_called?"true":"false",r->pointer_ret,r->read_called?"true":"false",
               r->read_ret,r->stop_seen?"true":"false",r->bytes[0],r->bytes[1],r->begin_us,r->end_us);
    }
    printf("]}\nEND mcp23017-controller-v1\n"); stdio_flush();
    for (;;) sleep_ms(1000);
}
