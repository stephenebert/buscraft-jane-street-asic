// SPDX-License-Identifier: GPL-2.0-only
/* Replaces the pinned driver's IRQ handler. Metadata describes one observed
 * transition during synchronous nested dispatch; it is never a GPIO reading. */
static int mcp23s08_get_irq_event_level(struct gpio_chip *chip, unsigned int pin)
{
	struct mcp23s08 *mcp = gpiochip_get_data(chip);
	unsigned long flags;
	int level = -ENODATA;

	spin_lock_irqsave(&mcp->irq_event_lock, flags);
	if (mcp->irq_event_valid && mcp->irq_event_owner == current &&
	    mcp->irq_event_pin == pin)
		level = mcp->irq_event_level;
	spin_unlock_irqrestore(&mcp->irq_event_lock, flags);
	return level;
}

static void mcp23s08_dispatch_event(struct mcp23s08 *mcp, unsigned int pin,
				  unsigned int level)
{
	unsigned long flags;
	unsigned int child_irq = irq_find_mapping(mcp->chip.irq.domain, pin);

	if (!child_irq)
		return;
	spin_lock_irqsave(&mcp->irq_event_lock, flags);
	if (WARN_ON_ONCE(mcp->irq_event_valid)) {
		spin_unlock_irqrestore(&mcp->irq_event_lock, flags);
		return;
	}
	mcp->irq_event_pin = pin;
	mcp->irq_event_level = level;
	mcp->irq_event_owner = current;
	mcp->irq_event_valid = true;
	spin_unlock_irqrestore(&mcp->irq_event_lock, flags);

	/* All nested actions run synchronously in this task. Keep the immutable
	 * snapshot available to every action, without holding the bus mutex. */
	handle_nested_irq(child_irq);

	spin_lock_irqsave(&mcp->irq_event_lock, flags);
	mcp->irq_event_valid = false;
	mcp->irq_event_owner = NULL;
	spin_unlock_irqrestore(&mcp->irq_event_lock, flags);
}

static irqreturn_t mcp23s08_irq(int irq, void *data)
{
	struct mcp23s08 *mcp = data;
	int intcap, intcon, intf, defval, gpio, gpio_orig, i;
	unsigned int pins[32], levels[32], count = 0, n;
	bool previous, captured, present, cap_changed, changed, selected;

	mutex_lock(&mcp->lock);
	if (mcp_read(mcp, MCP_INTF, &intf) || !intf)
		goto unlock;
	if (mcp_read(mcp, MCP_INTCAP, &intcap) ||
	    mcp_read(mcp, MCP_INTCON, &intcon) ||
	    mcp_read(mcp, MCP_DEFVAL, &defval) ||
	    mcp_read(mcp, MCP_GPIO, &gpio))
		goto unlock;
	if (WARN_ON_ONCE(mcp->chip.ngpio > 16))
		goto unlock;

	gpio_orig = mcp->cached_gpio;
	/* Build a bounded local list from successful register observations.
	 * An INTF bit owns only its own pin's capture. Unflagged pins use the
	 * cached-to-current transition only. This is not a hardware event FIFO. */
	for (i = 0; i < mcp->chip.ngpio; ++i) {
		previous = !!(gpio_orig & BIT(i));
		captured = !!(intcap & BIT(i));
		present = !!(gpio & BIT(i));
		cap_changed = !!(intf & BIT(i)) && previous != captured;
		changed = previous != present;
		if (intcon & BIT(i)) {
			/* Preserve the pinned driver's level-mode decision. */
			selected = ((changed || cap_changed) &&
				((present && (mcp->irq_rise & BIT(i))) ||
				 (!present && (mcp->irq_fall & BIT(i))))) ||
				(present != !!(defval & BIT(i)));
			if (selected) {
				pins[count] = i; levels[count++] = present;
			}
			continue;
		}
		if (intf & BIT(i)) {
			selected = captured ? !!(mcp->irq_rise & BIT(i)) :
				!!(mcp->irq_fall & BIT(i));
			if (previous != captured && selected) {
				pins[count] = i; levels[count++] = captured;
			}
			previous = captured;
		}
		selected = present ? !!(mcp->irq_rise & BIT(i)) :
			!!(mcp->irq_fall & BIT(i));
		if (previous != present && selected) {
			pins[count] = i; levels[count++] = present;
		}
	}
	mcp->cached_gpio = gpio;
	mutex_unlock(&mcp->lock);

	for (n = 0; n < count; ++n)
		mcp23s08_dispatch_event(mcp, pins[n], levels[n]);
	return IRQ_HANDLED;
unlock:
	/* No metadata or partial cache update is published on read failure.
	 * A destructive read may already have cleared hardware state; recovery
	 * of events across I2C failures is outside this bounded contract. */
	mutex_unlock(&mcp->lock);
	return IRQ_HANDLED;
}
