// SPDX-License-Identifier: GPL-2.0-only
/* Virtual read-only SPI controller. The unmodified thermocouple driver calls
 * the ordinary SPI core; every response byte comes from the RTL transport.
 */
#include <linux/module.h>
#include <linux/device.h>
#include <linux/spi/spi.h>
#include <linux/miscdevice.h>
#include <linux/fs.h>
#include <linux/uaccess.h>
#include <linux/mutex.h>
#include <linux/wait.h>
#include <linux/spinlock.h>
#include <linux/jiffies.h>
#include "guest_protocol.h"

static struct device *parent;
static struct spi_controller *controller;
static struct spi_device *sensor;
static DEFINE_MUTEX(rpc_lock);
static DEFINE_MUTEX(probe_lock);
static DEFINE_SPINLOCK(state_lock);
static DECLARE_WAIT_QUEUE_HEAD(request_wait);
static DECLARE_WAIT_QUEUE_HEAD(reply_wait);
static struct mx_packet request_packet, reply_packet;
static struct mx_state state;
static bool request_ready, request_taken, reply_ready, shutting_down;

static int rpc(struct mx_packet *packet)
{
    unsigned long flags;
    long waited;
    int ret = mutex_lock_interruptible(&rpc_lock);
    if (ret)
        return ret;
    spin_lock_irqsave(&state_lock, flags);
    packet->version = MX_VERSION;
    packet->id = ++state.started;
    request_packet = *packet;
    request_ready = true;
    request_taken = reply_ready = false;
    state.busy = 1;
    spin_unlock_irqrestore(&state_lock, flags);
    wake_up_interruptible(&request_wait);
    /* A missing transport is an infrastructure failure, not a sensor fault. */
    waited = wait_event_interruptible_timeout(reply_wait,
              READ_ONCE(reply_ready) || READ_ONCE(shutting_down),
              msecs_to_jiffies(120000));
    spin_lock_irqsave(&state_lock, flags);
    if (waited <= 0 || shutting_down) {
        ++state.protocol_errors;
        ret = waited < 0 ? (int)waited : -ETIMEDOUT;
    } else {
        *packet = reply_packet;
        ret = packet->status;
    }
    state.last_status = ret;
    ++state.completed;
    state.busy = 0;
    request_ready = request_taken = reply_ready = false;
    spin_unlock_irqrestore(&state_lock, flags);
    mutex_unlock(&rpc_lock);
    return ret;
}

static int transfer(struct spi_controller *ctlr, struct spi_message *message)
{
    struct spi_transfer *xfer;
    struct mx_packet packet = { .length = MX_BYTES };
    int ret = -EOPNOTSUPP;
    /* This fixture exercises the driver's native four-byte spi_read only. */
    if (!list_is_singular(&message->transfers) || message->spi->mode != SPI_MODE_0)
        goto done;
    xfer = list_first_entry(&message->transfers, struct spi_transfer, transfer_list);
    if (xfer->len != MX_BYTES || !xfer->rx_buf || xfer->tx_buf || xfer->cs_change ||
        xfer->bits_per_word != 8 || xfer->speed_hz != 156250)
        goto done;
    ret = rpc(&packet);
    if (!ret) {
        memcpy(xfer->rx_buf, packet.data, MX_BYTES);
        message->actual_length = MX_BYTES;
    }
done:
    message->status = ret;
    spi_finalize_current_message(ctlr);
    return 0;
}

static ssize_t fixture_read(struct file *file, char __user *buf, size_t size,
                            loff_t *offset)
{
    struct mx_packet packet;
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
    return copy_to_user(buf, &packet, sizeof(packet)) ? -EFAULT : sizeof(packet);
}

static ssize_t fixture_write(struct file *file, const char __user *buf,
                             size_t size, loff_t *offset)
{
    struct mx_packet packet;
    unsigned long flags;
    int ret = size;
    if (size != sizeof(packet))
        return -EINVAL;
    if (copy_from_user(&packet, buf, sizeof(packet)))
        return -EFAULT;
    spin_lock_irqsave(&state_lock, flags);
    if (!request_ready || !request_taken || reply_ready ||
        packet.version != MX_VERSION || packet.id != request_packet.id ||
        packet.length != MX_BYTES || packet.status > 0 || packet.status < -4095) {
        ++state.protocol_errors;
        ret = -EPROTO;
    } else {
        reply_packet = packet;
        reply_ready = true;
    }
    spin_unlock_irqrestore(&state_lock, flags);
    if (ret > 0)
        wake_up_interruptible(&reply_wait);
    return ret;
}

static long fixture_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
    struct spi_board_info board = {
        .modalias = "max31855k", .max_speed_hz = 156250,
        .chip_select = 0, .mode = SPI_MODE_0,
    };
    struct mx_state snapshot;
    unsigned long flags;
    int ret;
    switch (cmd) {
    case MX_IOC_PROBE:
        mutex_lock(&probe_lock);
        if (sensor) {
            ret = -EALREADY;
        } else {
            sensor = spi_new_device(controller, &board);
            ret = !sensor || !sensor->dev.driver ? -ENODEV : 0;
            if (!ret)
                pr_info("MX_BINDING spi_id=%s driver=%s mode=%u speed_hz=%u\n",
                        sensor->modalias, sensor->dev.driver->name,
                        sensor->mode, sensor->max_speed_hz);
        }
        mutex_unlock(&probe_lock);
        return ret;
    case MX_IOC_STATE:
        spin_lock_irqsave(&state_lock, flags);
        snapshot = state;
        spin_unlock_irqrestore(&state_lock, flags);
        return copy_to_user((void __user *)arg, &snapshot, sizeof(snapshot)) ? -EFAULT : 0;
    default:
        return -ENOTTY;
    }
}

static const struct file_operations fixture_fops = {
    .owner = THIS_MODULE, .read = fixture_read, .write = fixture_write,
    .unlocked_ioctl = fixture_ioctl, .llseek = no_llseek,
};
static struct miscdevice fixture_misc = {
    .minor = MISC_DYNAMIC_MINOR, .name = "mx_fixture",
    .fops = &fixture_fops, .mode = 0600,
};

static int __init fixture_init(void)
{
    int ret;
    parent = root_device_register("buscraft-spi");
    if (IS_ERR(parent))
        return PTR_ERR(parent);
    controller = spi_alloc_master(parent, 0);
    if (!controller) {
        ret = -ENOMEM;
        goto fail_parent;
    }
    controller->bus_num = -1;
    controller->num_chipselect = 1;
    controller->mode_bits = SPI_CPOL | SPI_CPHA;
    controller->bits_per_word_mask = SPI_BPW_MASK(8);
    controller->max_speed_hz = 156250;
    controller->transfer_one_message = transfer;
    ret = spi_register_controller(controller);
    if (ret) {
        spi_controller_put(controller);
        goto fail_parent;
    }
    ret = misc_register(&fixture_misc);
    if (ret) {
        spi_unregister_controller(controller);
        goto fail_parent;
    }
    pr_info("MX fixture ready bus=%d mode=0 speed_hz=156250\n", controller->bus_num);
    return 0;
fail_parent:
    root_device_unregister(parent);
    return ret;
}

static void __exit fixture_exit(void)
{
    WRITE_ONCE(shutting_down, true);
    wake_up_interruptible(&request_wait);
    wake_up_interruptible(&reply_wait);
    misc_deregister(&fixture_misc);
    if (sensor)
        spi_unregister_device(sensor);
    spi_unregister_controller(controller);
    root_device_unregister(parent);
}
module_init(fixture_init);
module_exit(fixture_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Virtual SPI transport for the unchanged MAX31855 IIO driver");
