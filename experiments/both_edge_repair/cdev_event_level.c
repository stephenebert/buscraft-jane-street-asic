// SPDX-License-Identifier: GPL-2.0-only
/* Optional dispatch metadata, distinct from live GPIO value operations. */
static int gpio_irq_event_level(struct gpio_desc *desc)
{
	struct gpio_chip *chip = desc->gdev->chip;
	int level;

	if (!chip)
		return -ENODEV;
	if (!chip->get_irq_event_level)
		return gpiod_get_value_cansleep(desc);
	level = chip->get_irq_event_level(chip, gpio_chip_hwgpio(desc));
	if (level < 0)
		return level;
	if (level > 1)
		return -EINVAL;
	if (test_bit(FLAG_ACTIVE_LOW, &desc->flags))
		level = !level;
	return level;
}
