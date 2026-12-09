# SPDX-License-Identifier: GPL-2.0-only
"""Apply one reviewed change to one hash-pinned historical source."""
import hashlib

BASE_SHA256 = 'a97d31530c474c17ee28d983740322c5c357e5a58be8bd2ed3bf30574004b884'
OLD = '''		if (((gpio_bit_changed || intcap_changed) &&
			(BIT(i) & mcp->irq_rise) && gpio_set) ||
		    ((gpio_bit_changed || intcap_changed) &&
			(BIT(i) & mcp->irq_fall) && !gpio_set) ||
		    defval_changed) {'''
NEW = '''		/* Preserve the current-level notification, including the return
		 * edge of a captured pulse. Also retain the captured direction
		 * for a single-edge subscriber when this pin owns an INTF bit.
		 * INTCAP is a snapshot, not an event FIFO: dispatch at most once
		 * per pin/service. Both-edge consumers still classify the event
		 * from GPIO, so keep their existing coalesced behavior.
		 */
		if (((gpio_bit_changed || intcap_changed) &&
			(BIT(i) & mcp->irq_rise) && gpio_set) ||
		    ((gpio_bit_changed || intcap_changed) &&
			(BIT(i) & mcp->irq_fall) && !gpio_set) ||
		    (intcap_changed && !(intcon & BIT(i)) &&
			(BIT(i) & mcp->irq_rise) &&
			!(BIT(i) & mcp->irq_fall) && (intcap & BIT(i))) ||
		    (intcap_changed && !(intcon & BIT(i)) &&
			(BIT(i) & mcp->irq_fall) &&
			!(BIT(i) & mcp->irq_rise) && !(intcap & BIT(i))) ||
		    defval_changed) {'''


def apply(raw):
    if hashlib.sha256(raw).hexdigest() != BASE_SHA256:
        raise ValueError('wrong pinned complete_fix source')
    source = raw.decode()
    if source.count(OLD) != 1:
        raise ValueError('expected exactly one pinned notification predicate')
    return source.replace(OLD, NEW, 1).encode()
