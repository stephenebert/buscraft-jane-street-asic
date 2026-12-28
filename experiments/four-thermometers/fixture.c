// SPDX-License-Identifier: GPL-2.0-only
/* Virtual I2C controller. The matrix driver and sensor data are outside it. */
#include <linux/atomic.h>
#include <linux/fs.h>
#include <linux/i2c.h>
#include <linux/jiffies.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/uaccess.h>
#include <linux/wait.h>
#include "wire.h"

static DEFINE_MUTEX(transfer_lock);
static DEFINE_MUTEX(packet_lock);
static DECLARE_WAIT_QUEUE_HEAD(request_available);
static DECLARE_WAIT_QUEUE_HEAD(reply_available);
static atomic_t open_server = ATOMIC_INIT(0);
static struct fixture_packet request_packet, reply_packet;
static bool pending, taken, answered;
static unsigned int sequence;

static int bridge_open(struct inode *inode, struct file *file)
{
    if (atomic_cmpxchg(&open_server, 0, 1))
        return -EBUSY;
    return nonseekable_open(inode, file);
}

static int bridge_release(struct inode *inode, struct file *file)
{
    atomic_set(&open_server, 0);
    wake_up_interruptible(&reply_available);
    return 0;
}

static ssize_t bridge_read(struct file *file, char __user *buf, size_t size,
                           loff_t *offset)
{
    int ret;

    if (size != sizeof(request_packet))
        return -EINVAL;
    if (file->f_flags & O_NONBLOCK) {
        if (!READ_ONCE(pending) || READ_ONCE(taken))
            return -EAGAIN;
    } else {
        ret = wait_event_interruptible(request_available,
                READ_ONCE(pending) && !READ_ONCE(taken));
        if (ret)
            return ret;
    }
    mutex_lock(&packet_lock);
    if (!pending || taken) {
        ret = -EAGAIN;
    } else if (copy_to_user(buf, &request_packet, sizeof(request_packet))) {
        ret = -EFAULT;
    } else {
        WRITE_ONCE(taken, true);
        ret = sizeof(request_packet);
    }
    mutex_unlock(&packet_lock);
    return ret;
}

static ssize_t bridge_write(struct file *file, const char __user *buf,
                            size_t size, loff_t *offset)
{
    struct fixture_packet reply;
    int ret;

    if (size != sizeof(reply))
        return -EINVAL;
    if (copy_from_user(&reply, buf, sizeof(reply)))
        return -EFAULT;
    mutex_lock(&packet_lock);
    if (!pending || !taken || answered ||
        reply.sequence != request_packet.sequence ||
        reply.length != request_packet.length ||
        reply.written != request_packet.written ||
        (reply.status != 1 && reply.status >= 0)) {
        ret = -EINVAL;
    } else {
        reply_packet = reply;
        WRITE_ONCE(answered, true);
        wake_up_interruptible(&reply_available);
        ret = sizeof(reply);
    }
    mutex_unlock(&packet_lock);
    return ret;
}

/* This harness tag selects a test case. It supplies no data or error result. */
static unsigned int phase;
module_param(phase, uint, 0644);

static int transfer(struct i2c_adapter *adapter, struct i2c_msg *msg, int count)
{
    long waited;
    int status;
    int written = 0, length = 0;
    struct i2c_msg *last;

    if (count < 1 || count > 2)
        return -EOPNOTSUPP;
    last = msg + count - 1;
    if (msg->addr > 127 || msg->addr != last->addr ||
        ((msg->flags | last->flags) & ~(I2C_M_RD | I2C_M_DMA_SAFE)))
        return -EOPNOTSUPP;
    if (!(msg->flags & I2C_M_RD))
        written = msg->len;
    if (last->flags & I2C_M_RD)
        length = last->len;
    if (!!written + !!length != count || written > FIXTURE_DATA_LEN ||
        length > FIXTURE_DATA_LEN)
        return -EOPNOTSUPP;
    status = mutex_lock_interruptible(&transfer_lock);
    if (status)
        return status;
    if (!atomic_read(&open_server)) {
        status = -ENOTCONN;
        goto unlock;
    }
    mutex_lock(&packet_lock);
    memset(&request_packet, 0, sizeof(request_packet));
    request_packet.sequence = ++sequence;
    request_packet.phase = READ_ONCE(phase);
    request_packet.address = msg->addr;
    request_packet.written = written;
    request_packet.length = length;
    if (written)
        memcpy(request_packet.data, msg->buf, written);
    WRITE_ONCE(taken, false);
    WRITE_ONCE(answered, false);
    WRITE_ONCE(pending, true);
    wake_up_interruptible(&request_available);
    mutex_unlock(&packet_lock);

    /* Virtual guest time can advance while gates are being computed.
     * The host supervising QEMU enforces the wall clock timeout. */
    waited = wait_event_interruptible(reply_available,
                READ_ONCE(answered) || !atomic_read(&open_server));
    mutex_lock(&packet_lock);
    if (waited < 0)
        status = waited;
    else if (!answered)
        status = -ENOTCONN;
    else {
        status = reply_packet.status;
        if (status == 1) {
            if (length)
                memcpy(last->buf, reply_packet.data, length);
            status = count;
        }
    }
    WRITE_ONCE(pending, false);
    mutex_unlock(&packet_lock);
unlock:
    mutex_unlock(&transfer_lock);
    return status;
}

static u32 functionality(struct i2c_adapter *adapter)
{
    return I2C_FUNC_I2C | I2C_FUNC_SMBUS_BYTE | I2C_FUNC_SMBUS_WORD_DATA |
           I2C_FUNC_SMBUS_BYTE_DATA;
}

static const struct file_operations bridge_ops = {
    .owner = THIS_MODULE,
    .open = bridge_open,
    .release = bridge_release,
    .read = bridge_read,
    .write = bridge_write,
};

static struct miscdevice bridge = {
    .minor = MISC_DYNAMIC_MINOR,
    .name = "buscraft-matrix",
    .fops = &bridge_ops,
};

static const struct i2c_algorithm algorithm = {
    .master_xfer = transfer,
    .functionality = functionality,
};

static struct i2c_adapter adapter = {
    .owner = THIS_MODULE,
    .name = FIXTURE_I2C_NAME,
    .algo = &algorithm,
};

static int __init fixture_init(void)
{
    int ret = misc_register(&bridge);

    if (ret)
        return ret;
    ret = i2c_add_adapter(&adapter);
    if (ret)
        misc_deregister(&bridge);
    return ret;
}

static void __exit fixture_exit(void)
{
    i2c_del_adapter(&adapter);
    misc_deregister(&bridge);
}

module_init(fixture_init);
module_exit(fixture_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Buscraft functional matrix pin transport");
