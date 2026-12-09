#include <inttypes.h>
#include <stdio.h>
#include "pico/stdlib.h"
#include "pico/stdio_usb.h"
#include "hardware/clocks.h"
#include "hardware/sync.h"
#include "host.h"
#include "capture.h"
#ifndef MCP_HOST_POLICY
#define MCP_HOST_POLICY 1
#endif
#ifndef MCP_HOST_MASK
#define MCP_HOST_MASK 3
#endif
#ifndef MCP_HOST_DECISION_US
#define MCP_HOST_DECISION_US 25
#endif
#ifndef MCP_HOST_STALE
#define MCP_HOST_STALE 0
#endif
#ifndef MCP_HOST_INPUT_EVENT
#define MCP_HOST_INPUT_EVENT 1
#endif
#ifndef MCP_HOST_STALL_US
#define MCP_HOST_STALL_US 0
#endif
static volatile uint32_t samples[CAP_WORDS];
static cap_t capture;static mh_host host;
static struct{uint64_t cycle;uint32_t kind,value;} events[256];
static unsigned count;static bool overflow;
static uint64_t h_now(void*x){(void)x;return time_us_64();}
static void h_delay(void*x,uint32_t us){(void)x;busy_wait_us_32(us);}
static uint32_t h_read(void*x){(void)x;return gpio_get_all();}
static void h_write(void*x,uint32_t m,uint32_t v){(void)x;gpio_put_masked(m,v);}
static uint32_t h_available(void*x){(void)x;return cap_available_words(&capture);}
static uint32_t h_word(void*x,uint32_t i){(void)x;return samples[i];}
static uint32_t h_loss(void*x){(void)x;return cap_loss(&capture)|(overflow?0x80000000u:0);}
static void h_event(void*x,uint32_t k,uint64_t t,uint32_t v){(void)x;if(count==256){overflow=true;return;}events[count].kind=k;events[count].cycle=t;events[count++].value=v;}
int main(void){
 const uint32_t outputs=0x7ffu|MH_RESET|MH_TRIGGER|MH_POLICY;
 for(unsigned p=0;p<=22;++p){gpio_init(p);gpio_disable_pulls(p);}
 gpio_init(28);gpio_disable_pulls(28);gpio_put_masked(outputs,0);gpio_set_dir_out_masked(outputs);
 if(!set_sys_clock_khz(120000,true)||clock_get_hz(clk_sys)!=CAP_SYS_HZ)for(;;)tight_loop_contents();
 stdio_init_all();while(!stdio_usb_connected())sleep_ms(10);
 while(getchar_timeout_us(100000)!='?')tight_loop_contents();
 printf("MCP23017_HOST_PREPARATION policy=%u mask=%u decision_us=%u stale=%u event=%u stall_us=%u sample_hz=%u physical_timing_verified=0\n",MCP_HOST_POLICY,MCP_HOST_MASK,MCP_HOST_DECISION_US,MCP_HOST_STALE,MCP_HOST_INPUT_EVENT,MCP_HOST_STALL_US,CAP_SAMPLE_HZ);
 printf("Arm controller and recorder first; send a. GP28 is policy, never clock probe in this firmware.\n");fflush(stdout);
 while(getchar_timeout_us(100000)!='a')tight_loop_contents();
 bool ok=cap_init(&capture,samples,CAP_WORDS,26,21)&&cap_arm(&capture);
 mh_init(&host,(mh_hal){NULL,h_now,h_delay,h_read,h_write,h_available,h_word,h_loss,h_event},MCP_HOST_POLICY,MCP_HOST_MASK,MCP_HOST_DECISION_US,MCP_HOST_STALE,MCP_HOST_INPUT_EVENT,MCP_HOST_STALL_US);
 if(!ok)host.error=MH_CAPTURE_LOSS;
 uint32_t irq=save_and_disable_interrupts();if(ok)ok=mh_run(&host);
 gpio_put_masked(MH_RESET|MH_TRIGGER|MH_POLICY,0);cap_stop(&capture);restore_interrupts(irq);
 if(overflow||cap_loss(&capture)){ok=false;if(host.error==MH_OK)host.error=MH_CAPTURE_LOSS;}
 printf("{\"role\":\"host\",\"transport_ok\":%s,\"error\":\"%s\",\"model_error\":\"%s\",\"transfers\":%"PRIu32",\"decisions\":%"PRIu32",\"commits\":%"PRIu32",\"pending\":%s,\"generation\":%"PRIu32",\"elapsed_us\":%"PRIu64",\"captured_words\":%"PRIu32",\"capture_loss\":%"PRIu32",\"event_overflow\":%s}\n",ok?"true":"false",mh_error_str(host.error),me_error_str(host.model_error),host.transfers,host.decisions,host.commits,host.session.pending?"true":"false",host.session.generation,host.elapsed_us,cap_available_words(&capture),cap_loss(&capture),overflow?"true":"false");
 for(unsigned i=0;i<count;++i)printf("event kind=%"PRIu32" cycle=%"PRIu64" value=%"PRIu32"\n",events[i].kind,events[i].cycle,events[i].value);
 printf("END mcp23017-host-v1 events=%u\n",count);fflush(stdout);for(;;)sleep_ms(1000);
}
