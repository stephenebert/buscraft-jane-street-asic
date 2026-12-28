// SPDX-License-Identifier: GPL-2.0
/* One test GPIO. No response bytes, schedules, per-read policies or holdoff.
 * Each output-low to input transition waits for the running digital model.
 * Virtual time spent waiting for the simulator is logged separately.
 */
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/gpio/driver.h>
#include <linux/gpio/machine.h>
#include <linux/irq.h>
#include <linux/irqdesc.h>
#include <linux/hrtimer.h>
#include <linux/timekeeping.h>
#include <linux/fs.h>
#include <linux/miscdevice.h>
#include <linux/mutex.h>
#include <linux/wait.h>
#include <linux/uaccess.h>
#include "link.h"
static DECLARE_WAIT_QUEUE_HEAD(next_request);
static DECLARE_WAIT_QUEUE_HEAD(response);
static DEFINE_MUTEX(packets);
static struct reading ask,answer;
static bool waiting,taken,answered;
static int wire_irq, driven, idx, serving=-1, calls, starts, releases;
static s64 start, low, zero, previous, last;
static u32 edges[COUNT];
static s64 samples[COUNT];
static int values[COUNT];
static struct platform_device *sensor;
static struct hrtimer timer;
static struct gpiod_lookup_table table = {
    .dev_id = "dht11",
    .table = {GPIO_LOOKUP("bc-live", 0, NULL, GPIO_ACTIVE_HIGH), {}},
};
static ssize_t get_request(struct file *file,char __user *data,size_t len,loff_t *off)
{
    int ret;
    if (len!=sizeof(ask)) return -EINVAL;
    ret=wait_event_interruptible(next_request,READ_ONCE(waiting) && !READ_ONCE(taken));
    if (ret) return ret;
    mutex_lock(&packets);
    if (!waiting || taken) ret=-EAGAIN;
    else if(copy_to_user(data,&ask,len)) ret=-EFAULT;
    else { WRITE_ONCE(taken,true); ret=len; }
    mutex_unlock(&packets);
    return ret;
}
static ssize_t give_answer(struct file *file,const char __user *data,size_t len,loff_t *off)
{
    struct reading msg;
    int i,ret;
    if (len!=sizeof(msg)) return -EINVAL;
    if(copy_from_user(&msg,data,len)) return -EFAULT;
    for(i=0;i<COUNT;i++)
        if(msg.edge[i]<10000 || msg.edge[i]>10000000 ||
           (i && msg.edge[i]<=msg.edge[i-1])) return -ERANGE;
    mutex_lock(&packets);
    if(!waiting || !taken || answered || msg.seq!=ask.seq) ret=-EINVAL;
    else {
        answer=msg;
        WRITE_ONCE(answered,true);
        wake_up_interruptible(&response);
        ret=len;
    }
    mutex_unlock(&packets);
    return ret;
}
static const struct file_operations ops={
    .owner=THIS_MODULE,.read=get_request,.write=give_answer
};
static struct miscdevice link_dev={.minor=MISC_DYNAMIC_MINOR,.name="sensor_link",.fops=&ops,.mode=0600};
static bool enabled;
static int stray;
static void mask(struct irq_data *d) {WRITE_ONCE(enabled,false);}
static void unmask(struct irq_data *d) {WRITE_ONCE(enabled,true);}
static int both(struct irq_data *d, unsigned int type)
{
    return type==IRQ_TYPE_EDGE_BOTH ? 0 : -EINVAL;
}
static const struct irq_chip irqs = {
    .name="live-test", .irq_mask=mask, .irq_unmask=unmask, .irq_set_type=both,
};
static int number(struct gpio_chip *c, unsigned int pin) {return wire_irq;}
static int direction(struct gpio_chip *c, unsigned int pin)
{
    return driven ? GPIO_LINE_DIRECTION_OUT : GPIO_LINE_DIRECTION_IN;
}
static int output(struct gpio_chip *c, unsigned int pin, int v)
{
    if (v || driven || (zero && idx!=COUNT)) return -EINVAL;
    start=ktime_get_ns();
    starts++;
    driven=1;
    return 0;
}
static int input(struct gpio_chip *c, unsigned int pin)
{
    int ret;
    if (!driven) return 0;
    low=ktime_get_ns()-start;
    releases++;
    previous=last;
    mutex_lock(&packets);
    memset(&ask,0,sizeof(ask));
    ask.seq=releases;
    ask.start=start;
    ask.low=low;
    ask.prev_end=previous;
    WRITE_ONCE(taken,false);
    WRITE_ONCE(answered,false);
    WRITE_ONCE(waiting,true);
    wake_up_interruptible(&next_request);
    mutex_unlock(&packets);
    ret=wait_event_interruptible(response,READ_ONCE(answered));
    mutex_lock(&packets);
    WRITE_ONCE(waiting,false);
    if(!ret) memcpy(edges,answer.edge,sizeof(edges));
    mutex_unlock(&packets);
    if(ret) return ret;
    idx=0;
    calls=0;
    driven=0;
    memset(samples,0,sizeof(samples));
    memset(values,0,sizeof(values));
    zero=ktime_get_ns();
    last=zero+edges[COUNT-1];
    hrtimer_start(&timer,ns_to_ktime(zero+edges[0]),HRTIMER_MODE_ABS);
    return 0;
}
static int get(struct gpio_chip *c, unsigned int pin)
{
    int j=serving;
    s64 t=ktime_get_ns()-zero;
    if (j<0) {stray++; return !driven;}
    while (j+1<COUNT && edges[j+1]<=t) j++;
    samples[serving]=t;
    values[serving]=j&1;
    calls++;
    return j&1;
}
static enum hrtimer_restart deliver(struct hrtimer *h)
{
    serving=idx;
    if(READ_ONCE(enabled)) generic_handle_irq(wire_irq);
    serving=-1;
    if (++idx>=COUNT) return HRTIMER_NORESTART;
    hrtimer_set_expires(h,ns_to_ktime(zero+edges[idx]));
    return HRTIMER_RESTART;
}
static struct gpio_chip gpio = {
    .label="bc-live", .owner=THIS_MODULE, .base=-1, .ngpio=1,
    .direction_input=input, .direction_output=output, .get_direction=direction,
    .get=get, .to_irq=number,
};
static ssize_t capture_show(struct device *dev,struct device_attribute *attr,char *buf)
{
    int i;
    ssize_t n=sysfs_emit(buf,"STATE %d %d %d %d %d %lld %lld %lld %lld %lld %u\n",
        starts,releases,driven,idx,calls,start,low,zero,last,ktime_get_ns(),ktime_get_resolution_ns());
    for(i=0;i<idx && i<COUNT;i++)
        n+=sysfs_emit_at(buf,n,"PIN %d %u %lld %d\n",i,edges[i],samples[i],values[i]);
    n+=sysfs_emit_at(buf,n,"CHECK %d %d\n",stray,enabled);
    return n;
}
static DEVICE_ATTR_RO(capture);
static int __init link_init(void)
{
    int err;
    err=misc_register(&link_dev);
    if(err) return err;
    hrtimer_setup(&timer,deliver,CLOCK_MONOTONIC,HRTIMER_MODE_ABS);
    wire_irq=irq_alloc_descs(-1,1,1,NUMA_NO_NODE);
    if (wire_irq<0) {err=wire_irq;goto misc;}
    irq_set_chip_and_handler(wire_irq,&irqs,handle_simple_irq);
    irq_clear_status_flags(wire_irq,IRQ_NOREQUEST);
    err=gpiochip_add_data(&gpio,NULL);
    if (err) goto free;
    gpiod_add_lookup_table(&table);
    sensor=platform_device_register_simple("dht11",PLATFORM_DEVID_NONE,NULL,0);
    if (IS_ERR(sensor)) {err=PTR_ERR(sensor); goto fail_gpio;}
    err=device_create_file(&sensor->dev,&dev_attr_capture);
    if (!err) return 0;
    platform_device_unregister(sensor);
fail_gpio:
    gpiod_remove_lookup_table(&table);
    gpiochip_remove(&gpio);
free:
    irq_free_descs(wire_irq,1);
misc:
    misc_deregister(&link_dev);
    return err;
}
module_init(link_init);
MODULE_DESCRIPTION("Test GPIO connected to a running thermometer simulator");
MODULE_LICENSE("GPL");
