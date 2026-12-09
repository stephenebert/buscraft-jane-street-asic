// SPDX-License-Identifier: GPL-2.0-only
/* A physical second source on the same level-low parent as an MCP23017.
 * This does not implement I2C or replace any MCP driver operation. GPIO27
 * drives one separate AND-gate input; INTA drives the other, never this net.
 */
#include <linux/module.h>
#include <linux/version.h>
#include <linux/platform_device.h>
#include <linux/of.h>
#include <linux/gpio/consumer.h>
#include <linux/interrupt.h>
#include <linux/irq.h>
#include <linux/miscdevice.h>
#include <linux/fs.h>
#include <linux/uaccess.h>
#include <linux/compat.h>
#include <linux/ktime.h>
#include <linux/spinlock.h>
#include "bridge_protocol.h"

struct bridge {
    struct gpio_desc *other, *parent;
    struct miscdevice misc;
    spinlock_t lock;
    atomic_t opened;
    struct ttb_status state;
};

static irqreturn_t parent_irq(int irq, void *cookie)
{
    struct bridge *b = cookie;
    unsigned long flags;
    bool ours;
    spin_lock_irqsave(&b->lock, flags);
    b->state.parent_irqs++;
    ours = b->state.other_pending;
    if (ours) {
        /* DT marks this active-low. Logical zero releases the AND input high.
         * Probe rejects sleeping GPIO controllers before requesting this IRQ. */
        gpiod_set_value(b->other, 0);
        b->state.other_pending = 0;
        b->state.serviced_ns = ktime_get_ns();
        b->state.other_services++;
    }
    spin_unlock_irqrestore(&b->lock, flags);
    return ours ? IRQ_WAKE_THREAD : IRQ_NONE;
}
static irqreturn_t other_thread(int irq, void *cookie)
{
    /* IRQF_ONESHOT agrees with the complete MCP driver's shared request. */
    return IRQ_HANDLED;
}

static long bridge_ioctl(struct file *file, unsigned int command,
                         unsigned long argument)
{
    struct bridge *b = container_of(file->private_data, struct bridge, misc);
    struct ttb_trigger trigger;
    struct ttb_status snapshot;
    unsigned long flags;
    u64 now;
    int ret = 0;
    if (command == TTB_TRIGGER && copy_from_user(&trigger,
                         (void __user *)argument, sizeof(trigger)))
        return -EFAULT;
    spin_lock_irqsave(&b->lock, flags);
    switch (command) {
    case TTB_PREPARE:
        if (b->state.other_pending || gpiod_get_value(b->parent)) {
            ret = -EBUSY;
            break;
        }
        b->state.generation++;
        b->state.prepared = 1;
        b->state.triggered_ns = b->state.serviced_ns = 0;
        b->state.parent_irqs = b->state.other_services = 0;
        break;
    case TTB_TRIGGER:
        now = ktime_get_ns();
        if (!b->state.prepared || b->state.triggered_ns ||
            trigger.generation != b->state.generation) {
            ret = -EPROTO;
            break;
        }
        /* This check is inside the kernel immediately before asserting the
         * local GPIO. A process paused after its userspace check cannot fire
         * an expired lease. It does not bound subsequent IRQ/I2C latency. */
        if (now >= trigger.deadline_ns ||
            trigger.deadline_ns - now > 20000000ULL) {
            ret = -ETIME;
            break;
        }
        b->state.other_pending = 1;
        b->state.triggered_ns = now;
        gpiod_set_value(b->other, 1);
        break;
    case TTB_CANCEL:
        gpiod_set_value(b->other, 0);
        b->state.other_pending = b->state.prepared = 0;
        break;
    case TTB_STATUS:
        break;
    default:
        ret = -ENOTTY;
    }
    snapshot = b->state;
    snapshot.parent_active = gpiod_get_value(b->parent);
    spin_unlock_irqrestore(&b->lock, flags);
    if (!ret && (command == TTB_STATUS || command == TTB_PREPARE) &&
        copy_to_user((void __user *)argument, &snapshot, sizeof(snapshot)))
        ret = -EFAULT;
    return ret;
}
static int bridge_open(struct inode *inode, struct file *file)
{
    struct bridge *b = container_of(file->private_data, struct bridge, misc);
    return atomic_cmpxchg(&b->opened, 0, 1) ? -EBUSY : 0;
}
static int bridge_release(struct inode *inode, struct file *file)
{
    struct bridge *b = container_of(file->private_data, struct bridge, misc);
    unsigned long flags;
    spin_lock_irqsave(&b->lock, flags);
    gpiod_set_value(b->other, 0);
    b->state.other_pending = b->state.prepared = 0;
    spin_unlock_irqrestore(&b->lock, flags);
    atomic_set(&b->opened, 0);
    return 0;
}
static const struct file_operations bridge_fops = {
    .owner = THIS_MODULE,
    .open = bridge_open,
    .release = bridge_release,
    .unlocked_ioctl = bridge_ioctl,
#ifdef CONFIG_COMPAT
    .compat_ioctl = compat_ptr_ioctl,
#endif
    .llseek = no_llseek,
};
static int bridge_probe(struct platform_device *pdev)
{
    struct device *dev = &pdev->dev;
    struct bridge *b;
    int irq, ret;
    b = devm_kzalloc(dev, sizeof(*b), GFP_KERNEL);
    if (!b) return -ENOMEM;
    spin_lock_init(&b->lock);
    atomic_set(&b->opened, 0);
    b->state.version = TTB_VERSION;
    b->other = devm_gpiod_get(dev, "other", GPIOD_OUT_LOW);
    if (IS_ERR(b->other)) return PTR_ERR(b->other);
    b->parent = devm_gpiod_get(dev, "parent", GPIOD_IN);
    if (IS_ERR(b->parent)) return PTR_ERR(b->parent);
    if (gpiod_cansleep(b->other) || gpiod_cansleep(b->parent) ||
        !gpiod_is_active_low(b->other) || !gpiod_is_active_low(b->parent))
        return -EINVAL;
    irq = platform_get_irq(pdev, 0);
    if (irq < 0) return irq;
    if (irq != gpiod_to_irq(b->parent) ||
        irq_get_trigger_type(irq) != IRQ_TYPE_LEVEL_LOW)
        return -EINVAL;
    ret = devm_request_threaded_irq(dev, irq, parent_irq, other_thread,
             IRQF_SHARED | IRQF_ONESHOT | IRQF_TRIGGER_LOW,
             "tt-physical-other", b);
    if (ret) return ret;
    b->misc.minor = MISC_DYNAMIC_MINOR;
    b->misc.name = "tt-linux-bridge";
    b->misc.fops = &bridge_fops;
    b->misc.parent = dev;
    b->misc.mode = 0600;
    platform_set_drvdata(pdev, b);
    return misc_register(&b->misc);
}
#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 11, 0)
static void bridge_remove(struct platform_device *pdev)
#else
static int bridge_remove(struct platform_device *pdev)
#endif
{
    struct bridge *b = platform_get_drvdata(pdev);
    misc_deregister(&b->misc);
    gpiod_set_value(b->other, 0);
#if LINUX_VERSION_CODE < KERNEL_VERSION(6, 11, 0)
    return 0;
#endif
}
static const struct of_device_id bridge_match[] = {
    { .compatible = "protocol-emulator,linux-bridge-v1" }, { }
};
MODULE_DEVICE_TABLE(of, bridge_match);
static struct platform_driver bridge_driver = {
    .probe = bridge_probe,
    .remove = bridge_remove,
    .driver = { .name = "tt-linux-bridge", .of_match_table = bridge_match,
                .suppress_bind_attrs = true },
};
module_platform_driver(bridge_driver);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Local shared-IRQ source with a monotonic arming deadline");
