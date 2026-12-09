// SPDX-License-Identifier: GPL-2.0-only
/* Register-snapshot controls for the exact compiled driver handler. This is
 * not the Linux/wire experiment and cannot establish actual device timing. */
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
typedef int irqreturn_t;
#define IRQ_HANDLED 1
#define BIT(i) (1U << (i))
#define MCP_DEFVAL 3
#define MCP_INTCON 4
#define MCP_INTF 7
#define MCP_INTCAP 8
#define MCP_GPIO 9
#define dev_dbg(...) ((void)0)
struct gpio_chip { void *parent; int ngpio; struct { void *domain; } irq; };
struct mcp23s08 { int lock, cached_gpio; unsigned irq_rise, irq_fall; struct gpio_chip chip; };
static unsigned values[10], counts[16], reads, fail_read;
static void mutex_lock(int *p) { if (*p) abort(); *p = 1; }
static void mutex_unlock(int *p) { if (!*p) abort(); *p = 0; }
static int mcp_read(struct mcp23s08 *m, unsigned r, int *v) {
    (void)m; if (++reads == fail_read) return -1; *v = values[r]; return 0;
}
static unsigned irq_find_mapping(void *domain, int pin) { (void)domain; return pin; }
static void handle_nested_irq(unsigned pin) { if (pin >= 16) abort(); ++counts[pin]; }
#include "handler.inc"
int main(void) {
    unsigned orig, flags, cap, con, def, gpio, rise, fall, failure;
    while (scanf("%u %u %u %u %u %u %u %u %u", &orig, &flags, &cap,
                 &con, &def, &gpio, &rise, &fall, &failure) == 9) {
        struct mcp23s08 m = { .cached_gpio = orig, .irq_rise = rise, .irq_fall = fall };
        m.chip.ngpio = 16;
        values[MCP_INTF] = flags; values[MCP_INTCAP] = cap;
        values[MCP_INTCON] = con; values[MCP_DEFVAL] = def; values[MCP_GPIO] = gpio;
        reads = 0; fail_read = failure;
        for (unsigned p = 0; p < 16; ++p) counts[p] = 0;
        mcp23s08_irq(0, &m);
        printf("%u %u %u", m.lock, m.cached_gpio, reads);
        for (unsigned p = 0; p < 16; ++p) printf(" %u", counts[p]);
        puts("");
    }
    return 0;
}
