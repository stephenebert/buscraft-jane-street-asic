// SPDX-License-Identifier: GPL-2.0-only
/* Virtual electrical wires for executing the unchanged physical host module.
 * Offset0 = source output, offset1 = parent input. Physical low on source
 * asserts the simulated level IRQ. No MCP, I2C, ASIC or Pi is simulated here. */
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/gpio/driver.h>
#include <linux/gpio/machine.h>
#include <linux/irq.h>
#include <linux/irqdesc.h>
#include <linux/irq_work.h>
#include <linux/interrupt.h>
#include <linux/spinlock.h>
static int parent = -1;
static bool masked = true, physical_high = true, stopping;
static DEFINE_SPINLOCK(wire_lock);
static struct irq_work delivery;
static struct platform_device *device;
static unsigned int assertions, releases;
static void queue(void)
{
    unsigned long flags; bool active;
    spin_lock_irqsave(&wire_lock, flags);
    active = !stopping && !masked && !physical_high;
    spin_unlock_irqrestore(&wire_lock, flags);
    if (active) irq_work_queue(&delivery);
}
static void mask(struct irq_data *d)
{
    unsigned long flags;
    spin_lock_irqsave(&wire_lock, flags); masked = true; spin_unlock_irqrestore(&wire_lock, flags);
}
static void unmask(struct irq_data *d)
{
    unsigned long flags;
    spin_lock_irqsave(&wire_lock, flags); masked = false; spin_unlock_irqrestore(&wire_lock, flags);
    queue();
}
static int type(struct irq_data *d, unsigned int t)
{
    if (t != IRQ_TYPE_LEVEL_LOW) return -EINVAL;
    irqd_set_trigger_type(d, t); return 0;
}
static struct irq_chip irqchip = { .name="ttb-test-level", .irq_mask=mask, .irq_unmask=unmask, .irq_set_type=type };
static void dispatch(struct irq_work *work)
{
    unsigned long flags; bool active;
    spin_lock_irqsave(&wire_lock, flags);
    active = !stopping && !masked && !physical_high;
    spin_unlock_irqrestore(&wire_lock, flags);
    if (active) generic_handle_irq(parent);
}
static int get(struct gpio_chip *c, unsigned int offset) { return READ_ONCE(physical_high); }
static void set(struct gpio_chip *c, unsigned int offset, int value)
{
    unsigned long flags;
    if (offset) return;
    spin_lock_irqsave(&wire_lock, flags);
    if (physical_high && !value) assertions++;
    if (!physical_high && value) releases++;
    physical_high = !!value;
    spin_unlock_irqrestore(&wire_lock, flags);
    queue();
}
static int input(struct gpio_chip *c, unsigned int offset) { return offset == 1 ? 0 : -EINVAL; }
static int output(struct gpio_chip *c, unsigned int offset, int value)
{ if (offset) return -EINVAL; set(c,offset,value); return 0; }
static int direction(struct gpio_chip *c, unsigned int offset) { return offset == 1; }
static int to_irq(struct gpio_chip *c, unsigned int offset) { return offset == 1 ? parent : -EINVAL; }
static struct gpio_chip gpio = {
    .label="ttb-test-gpio", .owner=THIS_MODULE, .base=-1, .ngpio=2,
    .get=get, .set=set, .direction_input=input, .direction_output=output,
    .get_direction=direction, .to_irq=to_irq, .can_sleep=false,
};
static struct gpiod_lookup_table lookup = {
    .dev_id = "tt-linux-bridge",
    .table = {
        GPIO_LOOKUP("ttb-test-gpio",0,"other",GPIO_ACTIVE_LOW),
        GPIO_LOOKUP("ttb-test-gpio",1,"parent",GPIO_ACTIVE_LOW), { },
    },
};
static int __init start(void)
{
    int ret; struct resource resource;
    init_irq_work(&delivery,dispatch);
    parent=irq_alloc_descs(-1,1,1,0);
    if (parent < 0) return parent;
    irq_set_chip_and_handler(parent,&irqchip,handle_level_irq);
    irq_clear_status_flags(parent,IRQ_NOREQUEST|IRQ_NOPROBE);
    ret=irq_set_irq_type(parent,IRQ_TYPE_LEVEL_LOW);
    if (ret) goto free_irq;
    ret=gpiochip_add_data(&gpio,NULL);
    if (ret) goto free_irq;
    gpiod_add_lookup_table(&lookup);
    resource=(struct resource){.start=parent,.end=parent,.flags=IORESOURCE_IRQ|IORESOURCE_IRQ_LOWLEVEL};
    device=platform_device_register_simple("tt-linux-bridge",-1,&resource,1);
    if (IS_ERR(device)) { ret=PTR_ERR(device); goto remove_gpio; }
    pr_info("TTB_GPIO_FIXTURE_READY irq=%d\n",parent);
    return 0;
remove_gpio:
    gpiod_remove_lookup_table(&lookup);gpiochip_remove(&gpio);
free_irq:
    irq_free_descs(parent,1);return ret;
}
static void __exit stop(void)
{
    platform_device_unregister(device);
    WRITE_ONCE(stopping,true); irq_work_sync(&delivery);
    gpiod_remove_lookup_table(&lookup);gpiochip_remove(&gpio);irq_free_descs(parent,1);
    pr_info("TTB_GPIO_FIXTURE_COUNTS assertions=%u releases=%u\n",assertions,releases);
}
module_init(start);module_exit(stop);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Virtual GPIO/level IRQ test harness, no physical hardware claim");
