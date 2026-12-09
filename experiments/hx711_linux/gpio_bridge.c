// SPDX-License-Identifier: GPL-2.0-only
/* Non-sleeping GPIO provider for the upstream HX711 driver's IRQ-disabled cycles.
 * QEMU's primary PL011 is reserved for RPC. hvc0 is the Linux console. */
#include <linux/gpio/driver.h>
#include <linux/gpio/machine.h>
#include <linux/io.h>
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/regulator/fixed.h>
#include <linux/regulator/machine.h>

#define SENSOR "hx711-gpio"
#define CHIP "buscraft-hx711-pins"
#define PL011_ADDR 0x09000000
#define UART_DR 0x00
#define UART_FR 0x18
#define UART_CR 0x30
#define UART_IMSC 0x38
#define UART_ICR 0x44
#define TX_FULL BIT(5)
#define RX_EMPTY BIT(4)

static void __iomem *uart;
static struct platform_device *sensor, *supply;
static unsigned int transport_errors;

/* The host watchdog terminates the entire VM on transport failure. */
static int exchange(u8 request)
{
	int reply;
	while (readl(uart + UART_FR) & TX_FULL)
		cpu_relax();
	writel(request, uart + UART_DR);
	while (readl(uart + UART_FR) & RX_EMPTY)
		cpu_relax();
	reply = readl(uart + UART_DR) & 0xff;
	if ((request == 'G' && reply != '0' && reply != '1') ||
	    (request != 'G' && reply != 'K'))
		transport_errors++;
	return reply;
}

static int get_pin(struct gpio_chip *gc, unsigned int pin)
{
	return exchange('G') == '1';
}
static void set_pin(struct gpio_chip *gc, unsigned int pin, int value)
{
	exchange(value ? 'H' : 'L');
}
static int direction_input(struct gpio_chip *gc, unsigned int pin)
{
	return pin == 1 ? 0 : -EINVAL;
}
static int direction_output(struct gpio_chip *gc, unsigned int pin, int value)
{
	if (pin != 0)
		return -EINVAL;
	set_pin(gc, pin, value);
	return 0;
}
static struct gpio_chip chip = {
	.label = CHIP, .owner = THIS_MODULE, .base = -1, .ngpio = 2,
	.get = get_pin, .set = set_pin, .direction_input = direction_input,
	.direction_output = direction_output,
};
static struct gpiod_lookup_table mapping = {
	.dev_id = SENSOR,
	.table = {
		GPIO_LOOKUP(CHIP, 0, "sck", GPIO_ACTIVE_HIGH),
		GPIO_LOOKUP(CHIP, 1, "dout", GPIO_ACTIVE_HIGH), {}
	}
};
static struct regulator_consumer_supply avdd = REGULATOR_SUPPLY("avdd", SENSOR);
static struct regulator_init_data regulator_data = {
	.constraints = { .always_on = 1 },
	.num_consumer_supplies = 1, .consumer_supplies = &avdd,
};
static struct fixed_voltage_config fixed = {
	.supply_name = "hx711-3v3", .microvolts = 3300000, .enabled_at_boot = 1,
	.init_data = &regulator_data,
};

/* Application boundaries annotate GPIO traffic without supplying data. */
static int mark_start(const char *value, const struct kernel_param *kp)
{
	if (!uart || !(*value == 'a' || *value == 'b'))
		return -EINVAL;
	exchange(*value);
	return transport_errors ? -EIO : 0;
}
static const struct kernel_param_ops mark_ops = { .set = mark_start };
module_param_cb(mark, &mark_ops, NULL, 0200);
module_param(transport_errors, uint, 0444);

static int __init bridge_init(void)
{
	int ret;
	uart = ioremap(PL011_ADDR, 0x1000);
	if (!uart)
		return -ENOMEM;
	writel(0, uart + UART_IMSC);
	writel(0x7ff, uart + UART_ICR);
	writel(3 << 5, uart + 0x2c); /* 8 bits, FIFO off */
	writel(BIT(0) | BIT(8) | BIT(9), uart + UART_CR);
	ret = gpiochip_add_data(&chip, NULL);
	if (ret)
		goto unmap;
	gpiod_add_lookup_table(&mapping);
	supply = platform_device_register_data(NULL, "reg-fixed-voltage", -1, &fixed, sizeof(fixed));
	if (IS_ERR(supply)) {
		ret = PTR_ERR(supply);
		goto remove_gpio;
	}
	sensor = platform_device_register_simple(SENSOR, -1, NULL, 0);
	if (IS_ERR(sensor)) {
		ret = PTR_ERR(sensor);
		goto remove_supply;
	}
	return 0;
remove_supply:
	platform_device_unregister(supply);
remove_gpio:
	gpiod_remove_lookup_table(&mapping);
	gpiochip_remove(&chip);
unmap:
	iounmap(uart);
	return ret;
}
static void __exit bridge_exit(void)
{
	platform_device_unregister(sensor);
	platform_device_unregister(supply);
	gpiod_remove_lookup_table(&mapping);
	gpiochip_remove(&chip);
	iounmap(uart);
}
module_init(bridge_init);
module_exit(bridge_exit);
MODULE_LICENSE("GPL");
