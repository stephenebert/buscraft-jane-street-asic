# SPDX-License-Identifier: GPL-2.0-only
"""Exact source-bound experimental driver and GPIO-core patches."""
import hashlib
from pathlib import Path
import re
from experiments.short_pulse_repair.patch import apply as prior_capture_fix

HERE=Path(__file__).resolve().parent
PINS={
    'drivers/gpio/gpiolib-cdev.c':'2858624bea6010bb05576ac55b05a985e4ceec95e6c1fa9e0e8ff3a19fd39c32',
    'include/linux/gpio/driver.h':'f893cbe4de09eeb597c3cfcc3502c0bfb32e14dde9ff2aa4b178d876577eda2f',
    'pinctrl-mcp23s08.c':'a97d31530c474c17ee28d983740322c5c357e5a58be8bd2ed3bf30574004b884',
    'pinctrl-mcp23s08.h':'77fafe1e402c3fa7a4168404fca547eb7fa7290f311c13480155c5229ca0b343',
}


def once(text,before,after):
    if text.count(before)!=1: raise ValueError('patch anchor absent or repeated: '+before[:60])
    return text.replace(before,after,1)


def patch(name,raw):
    if hashlib.sha256(raw).hexdigest()!=PINS[name]: raise ValueError('wrong pinned source: '+name)
    text=raw.decode()
    if name=='include/linux/gpio/driver.h':
        anchor='\tint\t\t\t(*get_multiple)(struct gpio_chip *gc,\n'
        field='''	/* Optional immutable raw event-level snapshot. Valid only in the
	 * current synchronous nested-IRQ dispatch; never a live GPIO read.
	 * Return 0/1, or a negative error when no matching dispatch exists.
	 * Multiple nested actions may inspect the same snapshot. */
	int			(*get_irq_event_level)(struct gpio_chip *gc,
						unsigned int offset);
'''
        text=once(text,anchor,field+anchor)
    elif name=='drivers/gpio/gpiolib-cdev.c':
        anchor='static irqreturn_t edge_irq_thread(int irq, void *p)\n'
        text=once(text,anchor,(HERE/'cdev_event_level.c').read_text()+'\n'+anchor)
        for subject in ('line','le'):
            old='\t\tint level = gpiod_get_value_cansleep('+subject+'->desc);\n'
            new='\t\tint level = gpio_irq_event_level('+subject+'->desc);\n\n\t\tif (level < 0)\n\t\t\treturn IRQ_NONE;\n'
            text=once(text,old,new)
    elif name=='pinctrl-mcp23s08.h':
        text=once(text,'#include <linux/mutex.h>\n','#include <linux/mutex.h>\n#include <linux/spinlock.h>\n')
        text=once(text,'struct device;\n','struct device;\nstruct task_struct;\n')
        text=once(text,'\tstruct mutex\t\tlock;\n','''	struct mutex		lock;
	spinlock_t		irq_event_lock;
	struct task_struct	*irq_event_owner;
	unsigned int		irq_event_pin;
	unsigned int		irq_event_level;
	bool			irq_event_valid;
''')
    else:
        text=once(text,'#include <linux/mutex.h>\n','#include <linux/mutex.h>\n#include <linux/sched.h>\n')
        pattern=r'^static irqreturn_t mcp23s08_irq\(int irq, void \*data\)\n\{.*?^\}\n'
        matches=list(re.finditer(pattern,text,re.M|re.S))
        if len(matches)!=1: raise ValueError('handler not unique')
        m=matches[0];text=text[:m.start()]+(HERE/'driver_irq.c').read_text()+text[m.end():]
        text=once(text,'\tmutex_init(&mcp->lock);\n','\tmutex_init(&mcp->lock);\n\tspin_lock_init(&mcp->irq_event_lock);\n\tmcp->irq_event_valid = false;\n\tmcp->irq_event_owner = NULL;\n')
        text=once(text,'\tmcp->chip.get = mcp23s08_get;\n','\tmcp->chip.get = mcp23s08_get;\n\tmcp->chip.get_irq_event_level = mcp23s08_get_irq_event_level;\n')
    return text.encode()
