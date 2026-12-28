// SPDX-License-Identifier: GPL-2.0-only
/* One open relay, one w1 master. A transaction is one reset or one bit.
 * The Linux w1 core holds the bus mutex across a series of transactions.
 * Neither this module nor the relay implements ROM operations.
 */
#include <linux/completion.h>
#include <linux/fs.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/uaccess.h>
#include <linux/w1.h>

static DECLARE_COMPLETION(request);
static DECLARE_COMPLETION(response);
static atomic_t in_use = ATOMIC_INIT(0);
static bool online;
static char command;
static u8 sample;

static u8 exchange(char op)
{
    if (!READ_ONCE(online))
        return 1;
    command = op;
    complete(&request);
    wait_for_completion(&response);
    return READ_ONCE(online) ? sample : 1;
}

static u8 slot_reset(void *data)
{
    return exchange('R');
}

static u8 slot_touch(void *data, u8 bit)
{
    return exchange(bit ? '1' : '0');
}

static struct w1_bus_master master = {
    .data = &in_use,
    .reset_bus = slot_reset,
    .touch_bit = slot_touch,
};

static int slot_open(struct inode *inode, struct file *file)
{
    int ret;

    if (atomic_cmpxchg(&in_use, 0, 1))
        return -EBUSY;
    reinit_completion(&request);
    reinit_completion(&response);
    WRITE_ONCE(online, true);
    ret = w1_add_master_device(&master);
    if (ret) {
        WRITE_ONCE(online, false);
        atomic_set(&in_use, 0);
    }
    return ret;
}

static int slot_release(struct inode *inode, struct file *file)
{
    WRITE_ONCE(online, false);
    complete(&response);
    w1_remove_master_device(&master);
    atomic_set(&in_use, 0);
    return 0;
}

static ssize_t slot_read(struct file *file, char __user *buf, size_t size, loff_t *pos)
{
    int ret;

    if (size != 1)
        return -EINVAL;
    ret = wait_for_completion_interruptible(&request);
    if (ret)
        return ret;
    return put_user(command, buf) ? -EFAULT : 1;
}

static ssize_t slot_write(struct file *file, const char __user *buf, size_t size,
                          loff_t *pos)
{
    char reply;

    if (size != 1)
        return -EINVAL;
    if (get_user(reply, buf))
        return -EFAULT;
    if (reply != '0' && reply != '1')
        return -EINVAL;
    sample = reply - '0';
    complete(&response);
    return 1;
}

static const struct file_operations slot_ops = {
    .owner = THIS_MODULE,
    .open = slot_open,
    .release = slot_release,
    .read = slot_read,
    .write = slot_write,
};
static struct miscdevice link = {
    .minor = MISC_DYNAMIC_MINOR,
    .name = "w1_slots",
    .mode = 0600,
    .fops = &slot_ops,
};
module_misc_device(link);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Single-bit 1-Wire transport to a host relay");
