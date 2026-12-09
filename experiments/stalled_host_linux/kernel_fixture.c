// SPDX-License-Identifier: GPL-2.0-only
/* Race-window copy of experiments/linux_integration/kernel_fixture.c.
 * The only addition is a read-only parent-unmask counter.
 * Virtual I2C controller and level interrupt line for the complete MCP driver.
 * No MCP handler is called here. Reads/writes cross the real I2C core and all
 * device values come from the userspace/RTL transport. The only local source
 * is one explicit interrupt from a different device on the shared parent.
 */
#include <linux/module.h>
#include <linux/i2c.h>
#include <linux/property.h>
#include <linux/miscdevice.h>
#include <linux/fs.h>
#include <linux/uaccess.h>
#include <linux/mutex.h>
#include <linux/wait.h>
#include <linux/interrupt.h>
#include <linux/irq.h>
#include <linux/irqdesc.h>
#include <linux/irq_work.h>
#include <linux/spinlock.h>
#include <linux/jiffies.h>
#include "../linux_integration/guest_protocol.h"

static struct i2c_adapter adapter;
static struct i2c_client *client;
static int parent_irq = -1;
static DEFINE_MUTEX(rpc_lock);
static DEFINE_MUTEX(probe_lock);
static DEFINE_SPINLOCK(state_lock);
static DECLARE_WAIT_QUEUE_HEAD(request_wait);
static DECLARE_WAIT_QUEUE_HEAD(reply_wait);
static struct li_packet request_packet, reply_packet;
static bool request_ready, request_taken, reply_ready, shutting_down;
static unsigned int next_id;
static bool mcp_level, other_level, irq_masked = true;
static unsigned int irq_count, other_count, xfer_count, protocol_errors;
static struct irq_work parent_work;
/* Read-only observation of handler completion. It never drives IRQ or GPIO. */
static unsigned int irq_unmasks;
module_param(irq_unmasks, uint, 0444);
MODULE_PARM_DESC(irq_unmasks, "Monotonic parent-unmask count; guest snapshots before ARM");

static void queue_level(void)
{
    unsigned long flags;
    bool ready;
    spin_lock_irqsave(&state_lock, flags);
    ready = !shutting_down && !irq_masked && (mcp_level || other_level);
    spin_unlock_irqrestore(&state_lock, flags);
    if (ready)
        irq_work_queue(&parent_work);
}

static void parent_mask(struct irq_data *data)
{
    unsigned long flags;
    spin_lock_irqsave(&state_lock, flags);
    irq_masked = true;
    spin_unlock_irqrestore(&state_lock, flags);
}

static void parent_unmask(struct irq_data *data)
{
    unsigned long flags;
    spin_lock_irqsave(&state_lock, flags);
    irq_masked = false;
    ++irq_unmasks;
    spin_unlock_irqrestore(&state_lock, flags);
    queue_level();
}

static int parent_set_type(struct irq_data *data, unsigned int type)
{
    if (type != IRQ_TYPE_LEVEL_LOW)
        return -EINVAL;
    irqd_set_trigger_type(data, type);
    return 0;
}

static struct irq_chip parent_chip = {
    .name = "li-level-parent",
    .irq_mask = parent_mask,
    .irq_unmask = parent_unmask,
    .irq_set_type = parent_set_type,
};

static void parent_dispatch(struct irq_work *work)
{
    unsigned long flags;
    bool active;
    spin_lock_irqsave(&state_lock, flags);
    active = !shutting_down && !irq_masked && (mcp_level || other_level);
    if (active)
        ++irq_count;
    spin_unlock_irqrestore(&state_lock, flags);
    if (active)
        generic_handle_irq(parent_irq);
}

static irqreturn_t shared_other(int irq, void *cookie)
{
    unsigned long flags;
    bool served;
    spin_lock_irqsave(&state_lock, flags);
    served = other_level;
    if (served) {
        other_level = false;
        ++other_count;
    }
    spin_unlock_irqrestore(&state_lock, flags);
    return served ? IRQ_HANDLED : IRQ_NONE;
}

static int rpc(struct li_packet *packet)
{
    unsigned long flags;
    long waited;
    int ret;
    ret = mutex_lock_interruptible(&rpc_lock);
    if (ret)
        return ret;
    packet->version = LI_VERSION;
    packet->id = ++next_id;
    spin_lock_irqsave(&state_lock, flags);
    request_packet = *packet;
    request_taken = false;
    reply_ready = false;
    request_ready = true;
    spin_unlock_irqrestore(&state_lock, flags);
    wake_up_interruptible(&request_wait);
    /* A missing broker is an infrastructure failure, never a driver verdict. */
    waited = wait_event_interruptible_timeout(reply_wait,
                    READ_ONCE(reply_ready) || READ_ONCE(shutting_down),
                    msecs_to_jiffies(120000));
    spin_lock_irqsave(&state_lock, flags);
    if (waited <= 0 || shutting_down) {
        ++protocol_errors;
        ret = waited < 0 ? (int)waited : -ETIMEDOUT;
    } else {
        *packet = reply_packet;
        mcp_level = !!packet->irq;
        ret = packet->status;
    }
    request_ready = false;
    request_taken = false;
    reply_ready = false;
    spin_unlock_irqrestore(&state_lock, flags);
    mutex_unlock(&rpc_lock);
    if (packet->op != LI_OP_ARM)
        queue_level();
    return ret;
}

static int transfer(struct i2c_adapter *adap, struct i2c_msg *msgs, int count)
{
    struct li_packet packet = { .op = LI_OP_XFER };
    unsigned long flags;
    int i, ret;
    if (count < 1 || count > LI_MAX_MSGS)
        return -EOPNOTSUPP;
    packet.count = count;
    for (i = 0; i < count; ++i) {
        if (msgs[i].addr != 0x20 || msgs[i].len > LI_MAX_DATA ||
            (msgs[i].flags & ~(I2C_M_RD | I2C_M_DMA_SAFE)))
            return -EOPNOTSUPP;
        packet.msgs[i].addr = msgs[i].addr;
        packet.msgs[i].flags = msgs[i].flags;
        packet.msgs[i].len = msgs[i].len;
        if (!(msgs[i].flags & I2C_M_RD))
            memcpy(packet.msgs[i].data, msgs[i].buf, msgs[i].len);
    }
    spin_lock_irqsave(&state_lock, flags);
    ++xfer_count;
    spin_unlock_irqrestore(&state_lock, flags);
    ret = rpc(&packet);
    if (ret == count)
        for (i = 0; i < count; ++i)
            if (msgs[i].flags & I2C_M_RD)
                memcpy(msgs[i].buf, packet.msgs[i].data, msgs[i].len);
    return ret;
}

static u32 functionality(struct i2c_adapter *adap)
{
    return I2C_FUNC_I2C;
}

static const struct i2c_algorithm algorithm = {
    .master_xfer = transfer,
    .functionality = functionality,
};

static ssize_t fixture_read(struct file *file, char __user *buf, size_t size,
                            loff_t *offset)
{
    struct li_packet packet;
    unsigned long flags;
    int ret;
    if (size != sizeof(packet))
        return -EINVAL;
    for (;;) {
        ret = wait_event_interruptible(request_wait,
            (READ_ONCE(request_ready) && !READ_ONCE(request_taken)) ||
             READ_ONCE(shutting_down));
        if (ret)
            return ret;
        if (READ_ONCE(shutting_down))
            return 0;
        spin_lock_irqsave(&state_lock, flags);
        if (request_ready && !request_taken) {
            packet = request_packet;
            request_taken = true;
            spin_unlock_irqrestore(&state_lock, flags);
            break;
        }
        spin_unlock_irqrestore(&state_lock, flags);
    }
    if (copy_to_user(buf, &packet, sizeof(packet)))
        return -EFAULT;
    return sizeof(packet);
}

static ssize_t fixture_write(struct file *file, const char __user *buf,
                             size_t size, loff_t *offset)
{
    struct li_packet packet;
    unsigned long flags;
    int i;
    if (size != sizeof(packet))
        return -EINVAL;
    if (copy_from_user(&packet, buf, sizeof(packet)))
        return -EFAULT;
    spin_lock_irqsave(&state_lock, flags);
    if (!request_ready || !request_taken || reply_ready ||
        packet.version != LI_VERSION || packet.id != request_packet.id ||
        packet.op != request_packet.op || packet.count != request_packet.count ||
        packet.irq > 1 || (packet.op == LI_OP_XFER && packet.status >= 0 && (u32)packet.status > packet.count))
        goto invalid;
    for (i = 0; i < packet.count; ++i)
        if (packet.msgs[i].addr != request_packet.msgs[i].addr ||
            packet.msgs[i].flags != request_packet.msgs[i].flags ||
            packet.msgs[i].len != request_packet.msgs[i].len)
            goto invalid;
    reply_packet = packet;
    reply_ready = true;
    spin_unlock_irqrestore(&state_lock, flags);
    wake_up_interruptible(&reply_wait);
    return size;
invalid:
    ++protocol_errors;
    spin_unlock_irqrestore(&state_lock, flags);
    return -EPROTO;
}

static const struct property_entry properties[] = {
    PROPERTY_ENTRY_BOOL("interrupt-controller"),
    { }
};
static const struct software_node device_node = {
    .name = "li-mcp23017",
    .properties = properties,
};

static long fixture_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
    struct li_packet packet = { 0 };
    struct li_state state;
    struct i2c_board_info board = { I2C_BOARD_INFO("mcp23017", 0x20) };
    unsigned long flags;
    u32 condition;
    int ret;
    switch (cmd) {
    case LI_IOC_PROBE:
        mutex_lock(&probe_lock);
        if (client) {
            mutex_unlock(&probe_lock);
            return -EALREADY;
        }
        board.irq = parent_irq;
        board.swnode = &device_node;
        client = i2c_new_client_device(&adapter, &board);
        ret = IS_ERR(client) ? PTR_ERR(client) : 0;
        if (IS_ERR(client))
            client = NULL;
        else if (!client->dev.driver)
            ret = -ENODEV;
        mutex_unlock(&probe_lock);
        return ret;
    case LI_IOC_ARM:
        if (copy_from_user(&condition, (void __user *)arg, sizeof(condition)))
            return -EFAULT;
        if (condition > 2 || !client)
            return -EINVAL;
        packet.op = LI_OP_ARM;
        packet.condition = condition;
        ret = rpc(&packet);
        if (ret)
            return ret;
        spin_lock_irqsave(&state_lock, flags);
        other_level = true;
        spin_unlock_irqrestore(&state_lock, flags);
        queue_level();
        return 0;
    case LI_IOC_STATE:
        spin_lock_irqsave(&state_lock, flags);
        state.parent_irqs = irq_count;
        state.shared_services = other_count;
        state.irq_level = mcp_level;
        state.other_level = other_level;
        state.masked = irq_masked;
        state.xfers = xfer_count;
        state.protocol_errors = protocol_errors;
        state.broker_busy = request_ready;
        spin_unlock_irqrestore(&state_lock, flags);
        return copy_to_user((void __user *)arg, &state, sizeof(state)) ? -EFAULT : 0;
    case LI_IOC_QUERY:
        packet.op = LI_OP_IRQ;
        ret = rpc(&packet);
        if (ret)
            return ret;
        return copy_to_user((void __user *)arg, &packet.irq, sizeof(packet.irq)) ? -EFAULT : 0;
    case LI_IOC_FINISH:
        packet.op = LI_OP_FINISH;
        if (copy_from_user(&packet.summary, (void __user *)arg, sizeof(packet.summary)))
            return -EFAULT;
        return rpc(&packet);
    default:
        return -ENOTTY;
    }
}

static const struct file_operations fixture_fops = {
    .owner = THIS_MODULE,
    .read = fixture_read,
    .write = fixture_write,
    .unlocked_ioctl = fixture_ioctl,
    .llseek = no_llseek,
};
static struct miscdevice fixture_misc = {
    .minor = MISC_DYNAMIC_MINOR,
    .name = "li_fixture",
    .fops = &fixture_fops,
    .mode = 0600,
};

static int __init fixture_init(void)
{
    int ret;
    init_irq_work(&parent_work, parent_dispatch);
    /* Linux I2C clients use irq == 0 to mean no interrupt connection. */
    parent_irq = irq_alloc_descs(-1, 1, 1, NUMA_NO_NODE);
    if (parent_irq < 0)
        return parent_irq;
    irq_set_chip_and_handler(parent_irq, &parent_chip, handle_level_irq);
    irq_modify_status(parent_irq, IRQ_NOREQUEST | IRQ_NOPROBE | IRQ_NOAUTOEN, IRQ_LEVEL);
    ret = request_irq(parent_irq, shared_other,
                      IRQF_SHARED | IRQF_ONESHOT | IRQF_TRIGGER_LOW,
                      "li-other-source", &adapter);
    if (ret)
        goto fail_irq;
    adapter.owner = THIS_MODULE;
    adapter.algo = &algorithm;
    strscpy(adapter.name, "RTL MCP regression adapter", sizeof(adapter.name));
    ret = i2c_add_adapter(&adapter);
    if (ret)
        goto fail_request;
    ret = misc_register(&fixture_misc);
    if (ret)
        goto fail_adapter;
    pr_info("LI fixture ready parent_irq=%d adapter=%d\n", parent_irq, adapter.nr);
    return 0;
fail_adapter:
    i2c_del_adapter(&adapter);
fail_request:
    free_irq(parent_irq, &adapter);
fail_irq:
    irq_set_chip_and_handler(parent_irq, NULL, NULL);
    irq_free_desc(parent_irq);
    return ret;
}

static void __exit fixture_exit(void)
{
    WRITE_ONCE(shutting_down, true);
    wake_up_interruptible(&request_wait);
    wake_up_interruptible(&reply_wait);
    misc_deregister(&fixture_misc);
    if (client)
        i2c_unregister_device(client);
    i2c_del_adapter(&adapter);
    free_irq(parent_irq, &adapter);
    irq_work_sync(&parent_work);
    irq_set_chip_and_handler(parent_irq, NULL, NULL);
    irq_free_desc(parent_irq);
}
module_init(fixture_init);
module_exit(fixture_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Explicit virtual controller and shared level IRQ for unchanged MCP23017 driver");
