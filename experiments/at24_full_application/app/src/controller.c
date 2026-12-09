/* SPDX-License-Identifier: Apache-2.0 */
#include <zephyr.h>
#include <device.h>
#include <drivers/eeprom.h>
#include <drivers/i2c.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <arch/posix/posix_trace.h>

static const char *mode;
static uint8_t memory[16], pending_value, pending_word;
static uint32_t ready_us;
static bool programming, load_armed;
static unsigned transfers, read_attempts, successful_reads;
static struct k_sem load_sem;
static struct k_timer load_timer;
static struct k_thread load_thread;
K_THREAD_STACK_DEFINE(load_stack, 2048);

static uint32_t now_us(void) { return k_cycle_get_32(); }

static void load_entry(void *a, void *b, void *c)
{
    ARG_UNUSED(a); ARG_UNUSED(b); ARG_UNUSED(c);
    k_sem_take(&load_sem, K_FOREVER);
    printk("EVENT worker_start us=%u uptime_ms=%lld\n", now_us(), (long long)k_uptime_get());
    k_busy_wait(5000);
    printk("EVENT worker_end us=%u uptime_ms=%lld\n", now_us(), (long long)k_uptime_get());
}

static void timer_expiry(struct k_timer *timer)
{
    ARG_UNUSED(timer);
    printk("EVENT timer us=%u uptime_ms=%lld\n", now_us(), (long long)k_uptime_get());
    k_sem_give(&load_sem);
}

static int configure(struct device *dev, uint32_t config)
{
    ARG_UNUSED(dev); ARG_UNUSED(config); return 0;
}

static int transfer(struct device *dev, struct i2c_msg *msgs,
                    uint8_t count, uint16_t address)
{
    ARG_UNUSED(dev);
    bool is_read = count == 2 && (msgs[1].flags & I2C_MSG_READ);
    uint32_t now = now_us();
    transfers++;
    if (is_read) read_attempts++;
    if (address != 0x50 || count < 1 || count > 2 ||
        (msgs[0].flags & I2C_MSG_READ) || msgs[0].len < 1) {
        printk("INVALID transfer=%u\n", transfers); return -EINVAL;
    }
    if (programming && strcmp(mode, "stuck") && now >= ready_us) {
        memory[pending_word] = pending_value;
        programming = false;
        printk("EVENT commit ready_us=%u observed_us=%u\n", ready_us, now);
    }
    if (programming) {
        printk("TRANSFER n=%u read=%u us=%u rc=%d ready_us=%u\n",
               transfers, is_read, now, -EIO, ready_us);
        if (!strcmp(mode, "delayed") && !load_armed) {
            load_armed = true;
            k_timer_start(&load_timer, K_USEC(100), K_NO_WAIT);
        }
        return -EIO;
    }
    uint8_t word = msgs[0].buf[0];
    if (word >= sizeof(memory)) return -EINVAL;
    if (is_read) {
        if (msgs[0].len != 1 || msgs[1].len != 1) return -EINVAL;
        msgs[1].buf[0] = memory[word];
        successful_reads++;
        printk("TRANSFER n=%u read=1 us=%u rc=0 value=%u\n",
               transfers, now, msgs[1].buf[0]);
    } else {
        if (count != 1 || msgs[0].len != 2) return -EINVAL;
        pending_word = word; pending_value = msgs[0].buf[1];
        if (!strcmp(mode, "instant")) memory[word] = pending_value;
        else { programming = true; ready_us = now + 2000; }
        printk("TRANSFER n=%u read=0 us=%u rc=0 value=%u ready_us=%u\n",
               transfers, now, pending_value, ready_us);
    }
    return 0;
}

static const struct i2c_driver_api api = {
    .configure = configure, .transfer = transfer,
};

static int init_controller(struct device *dev)
{
    ARG_UNUSED(dev);
    mode = getenv("AT24_CASE");
    if (!mode || (strcmp(mode, "instant") && strcmp(mode, "busy") &&
                  strcmp(mode, "delayed") && strcmp(mode, "stuck"))) {
        printk("INVALID AT24_CASE\n"); return -EINVAL;
    }
    memset(memory, 0xff, sizeof(memory));
    return 0;
}

DEVICE_AND_API_INIT(at24_controller, "AT24_TEST_I2C", init_controller,
                    NULL, NULL, POST_KERNEL, 40, &api);

void at24_test_setup(void)
{
    k_sem_init(&load_sem, 0, 1);
    k_timer_init(&load_timer, timer_expiry, NULL);
    k_thread_create(&load_thread, load_stack, K_THREAD_STACK_SIZEOF(load_stack),
                    load_entry, NULL, NULL, NULL, K_PRIO_PREEMPT(0), 0, K_NO_WAIT);
}

void at24_test_finish(int write_rc, int read_rc, uint8_t received)
{
    printk("RESULT mode=%s write_rc=%d read_rc=%d value=%u transfers=%u "
           "read_attempts=%u successful_reads=%u us=%u uptime_ms=%lld\n",
           mode, write_rc, read_rc, received, transfers, read_attempts,
           successful_reads, now_us(), (long long)k_uptime_get());
}
