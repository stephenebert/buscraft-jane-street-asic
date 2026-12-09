// SPDX-License-Identifier: GPL-2.0-only
/* Transport and explicit shared-IRQ service fixture for an unchanged Linux
 * handler excerpt. This is not a Linux kernel, IRQ core or hardware driver.
 * Register values come from complete pin-level I2C transactions in the bench.
 * The shim never invents a device value, input event or interrupt side effect. */
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
typedef int irqreturn_t;
#define IRQ_HANDLED 1
#define BIT(i) (1U << (i))
#define MCP_DEFVAL 0x03
#define MCP_INTCON 0x04
#define MCP_INTF 0x07
#define MCP_INTCAP 0x08
#define MCP_GPIO 0x09
#define dev_dbg(...) ((void)0)
struct gpio_chip { void *parent; int ngpio; struct { void *domain; } irq; };
struct mcp23s08 {
    int lock, cached_gpio;
    unsigned irq_rise, irq_fall;
    struct gpio_chip chip;
};
static int invocation, delivered, calls, pending, reads;
static void fail(const char *message) { fputs(message, stderr); exit(3); }
static void mutex_lock(int *lock) {
    if (*lock) fail("recursive mutex acquisition\n");
    *lock = 1;
}
static void mutex_unlock(int *lock) {
    if (!*lock) fail("unbalanced mutex release\n");
    *lock = 0;
}
static int receive_integer(int maximum) {
    int value;
    fflush(stdout);
    if (scanf("%d", &value) != 1 || value < 0 || value > maximum)
        fail("invalid transport response\n");
    return value;
}
static int mcp_read(struct mcp23s08 *mcp, unsigned reg, int *value) {
    (void)mcp;
    if (reg != MCP_INTF && reg != MCP_INTCAP && reg != MCP_INTCON &&
        reg != MCP_DEFVAL && reg != MCP_GPIO) fail("unexpected register\n");
    ++reads;
    printf("{\"kind\":\"read\",\"register\":%u,\"invocation\":%d,\"number\":%d}\n",
           reg * 2, invocation, reads);
    *value = receive_integer(65535);
    printf("{\"kind\":\"read_result\",\"register\":%u,\"invocation\":%d,\"value\":%d}\n",
           reg * 2, invocation, *value);
    return 0;
}
static unsigned irq_find_mapping(void *domain, int pin) {
    (void)domain;
    return (unsigned)pin + 100;
}
static void handle_nested_irq(unsigned irq) {
    if (irq != 100) fail("unexpected child IRQ\n");
    ++delivered;
    printf("{\"kind\":\"notification\",\"invocation\":%d,\"pin\":0}\n", invocation);
}
#include "handler.inc"
int main(void) {
    setvbuf(stdout, NULL, _IOLBF, 0);
    struct mcp23s08 mcp = {0};
    mcp.chip.ngpio = 16;
    mcp.irq_rise = 1;
    /* Another shared-line source supplies the initial service opportunity.
     * Subsequent service requires actual pending expander IRQ and an unlocked
     * handler. There is no simulated recovery from the intermediate lock leak. */
    for (invocation = 1; invocation <= 2; ++invocation) {
        if (invocation == 2 && (!pending || mcp.lock)) break;
        if (mcp23s08_irq(0, &mcp) != IRQ_HANDLED) fail("unexpected handler return\n");
        ++calls;
        printf("{\"kind\":\"return\",\"invocation\":%d,\"delivered\":%d,\"lock\":%d,\"cached_gpio\":%d}\n",
               invocation, delivered, mcp.lock, mcp.cached_gpio);
        printf("{\"kind\":\"irq_query\",\"invocation\":%d}\n", invocation);
        pending = receive_integer(1);
    }
    printf("{\"kind\":\"summary\",\"calls\":%d,\"delivered\":%d,\"irq\":%d,\"lock\":%d,\"reads\":%d}\n",
           calls, delivered, pending, mcp.lock, reads);
    return 0;
}
