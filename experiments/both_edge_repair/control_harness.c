// SPDX-License-Identifier: GPL-2.0-only
/* Snapshot/lifecycle harness for the exact candidate C fragments. Not a kernel. */
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
typedef int irqreturn_t;
#define IRQ_HANDLED 1
#define BIT(i) (1U << (i))
#define MCP_DEFVAL 3
#define MCP_INTCON 4
#define MCP_INTF 7
#define MCP_INTCAP 8
#define MCP_GPIO 9
#define WARN_ON_ONCE(x) (!!(x))
#define FLAG_ACTIVE_LOW 0
struct gpio_chip;
struct gpio_device { struct gpio_chip *chip; };
struct gpio_desc { struct gpio_device *gdev; unsigned offset; unsigned long flags; };
struct gpio_chip {
    int ngpio;
    struct { void *domain; } irq;
    void *data;
    int (*get_irq_event_level)(struct gpio_chip *, unsigned);
};
struct task_struct { int identity; };
struct task_struct owner={1}, other={2};
static struct task_struct *current=&owner;
struct mcp23s08 {
    int lock, cached_gpio, irq_event_lock;
    struct task_struct *irq_event_owner;
    unsigned irq_event_pin, irq_event_level;
    bool irq_event_valid;
    unsigned irq_rise, irq_fall;
    struct gpio_chip chip;
};
static unsigned values[10], reads, failure, live_reads, active_low;
static unsigned event_pin[32], event_level[32], events, scope_checks;
static struct mcp23s08 m;
static struct gpio_device device;
static void must(bool ok) { if (!ok) { fputs("control invariant failed\n",stderr); exit(3); } }
static void mutex_lock(int *p) { must(!*p); *p=1; }
static void mutex_unlock(int *p) { must(*p); *p=0; }
#define spin_lock_irqsave(p,f) do { (f)=0; mutex_lock(p); } while (0)
#define spin_unlock_irqrestore(p,f) do { (void)(f); mutex_unlock(p); } while (0)
static void *gpiochip_get_data(struct gpio_chip *chip) { return chip->data; }
static int test_bit(unsigned n,unsigned long *flags) { return !!(*flags & (1UL<<n)); }
static unsigned gpio_chip_hwgpio(struct gpio_desc *desc) { return desc->offset; }
static int gpiod_get_value_cansleep(struct gpio_desc *desc) {
    int level=!!(values[MCP_GPIO] & BIT(desc->offset));
    ++live_reads;
    return test_bit(FLAG_ACTIVE_LOW,&desc->flags) ? !level : level;
}
static int mcp_read(struct mcp23s08 *mc, unsigned reg, int *value) {
    (void)mc; if (++reads==failure) return -EIO; *value=values[reg]; return 0;
}
static unsigned irq_find_mapping(void *domain,int pin) { (void)domain; return pin+100; }
static void handle_nested_irq(unsigned irq);
#include "driver_irq.inc"
#include "cdev_event_level.inc"
static void handle_nested_irq(unsigned irq) {
    unsigned pin=irq-100;
    struct gpio_desc desc={.gdev=&device,.offset=pin,.flags=active_low};
    int first,second;
    must(!m.lock && !m.irq_event_lock && m.irq_event_valid && events<32);
    first=gpio_irq_event_level(&desc); second=gpio_irq_event_level(&desc);
    must(first>=0 && first==second); /* Every nested action can inspect metadata. */
    must(mcp23s08_get_irq_event_level(&m.chip,(pin+1)%16)==-ENODATA);
    current=&other; must(mcp23s08_get_irq_event_level(&m.chip,pin)==-ENODATA); current=&owner;
    /* A value operation during valid metadata still returns the live input. */
    must(gpiod_get_value_cansleep(&desc)==(!!(values[MCP_GPIO]&BIT(pin)) ^ !!active_low));
    event_pin[events]=pin;event_level[events++]=first;scope_checks+=4;
}
static int callback_value;
static int fixed_callback(struct gpio_chip *chip,unsigned pin) { (void)chip;(void)pin;return callback_value; }
static void core_controls(void) {
    struct gpio_desc desc={.gdev=&device,.offset=0,.flags=0};
    m.chip.get_irq_event_level=NULL; values[MCP_GPIO]=1; live_reads=0;
    must(gpio_irq_event_level(&desc)==1 && live_reads==1);
    desc.flags=1;must(gpio_irq_event_level(&desc)==0 && live_reads==2);
    m.chip.get_irq_event_level=fixed_callback;live_reads=0;
    for (int x=-5;x<=2;++x) {
        callback_value=x;
        for (unsigned low=0;low<=1;++low) {
            desc.flags=low;
            int expected=x<0 ? x : x>1 ? -EINVAL : (x ^ (int)low);
            must(gpio_irq_event_level(&desc)==expected && live_reads==0);
        }
    }
    desc.gdev->chip=NULL;must(gpio_irq_event_level(&desc)==-ENODEV);desc.gdev->chip=&m.chip;
}
int main(void) {
    char mode;
    unsigned orig,flags,cap,con,def,gpio,rise,fall,fail,low;
    device.chip=&m.chip; core_controls();
    while (scanf(" %c %u %u %u %u %u %u %u %u %u %u",&mode,&orig,&flags,&cap,&con,&def,&gpio,&rise,&fall,&fail,&low)==11) {
        if (mode=='N') { memset(&m,0,sizeof(m)); m.cached_gpio=orig; }
        else must(mode=='K');
        m.chip.ngpio=16;m.chip.data=&m;m.chip.get_irq_event_level=mcp23s08_get_irq_event_level;
        m.irq_rise=rise;m.irq_fall=fall;current=&owner;
        must(mcp23s08_get_irq_event_level(&m.chip,0)==-ENODATA);
        values[MCP_INTF]=flags;values[MCP_INTCAP]=cap;values[MCP_INTCON]=con;
        values[MCP_DEFVAL]=def;values[MCP_GPIO]=gpio;
        reads=events=scope_checks=live_reads=0;failure=fail;active_low=low;
        mcp23s08_irq(0,&m);
        must(!m.lock && !m.irq_event_lock && !m.irq_event_valid && !m.irq_event_owner);
        must(mcp23s08_get_irq_event_level(&m.chip,0)==-ENODATA);
        printf("%u %u %u %u",m.cached_gpio,reads,events,scope_checks);
        for (unsigned n=0;n<events;++n) printf(" %u:%u",event_pin[n],event_level[n]);
        puts("");
    }
    return 0;
}
