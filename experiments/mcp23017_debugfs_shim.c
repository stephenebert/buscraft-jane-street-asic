// SPDX-License-Identifier: GPL-2.0-only
/* Standalone shim for unchanged Linux regmap/debugfs/IRQ excerpts. This is
 * not Linux, a debugfs filesystem, an I2C controller, or a silicon model.
 * The offset-cache and filtering code is upstream; flat register caching,
 * allocation, user copies, device behavior and scheduling are explicit shims.
 * Only GPA0 rising, pin-change mode, BANK=0, sequential two-byte reads are used.
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <pthread.h>
#include <sys/types.h>

typedef long long native_loff_t;
#define loff_t native_loff_t
typedef int irqreturn_t;
#define IRQ_HANDLED 1
#define BIT(i) (1U << (i))
#define PAGE_SIZE 4096
#define MAX_ORDER 11
#define GFP_KERNEL 0
#define REGCACHE_NONE 0
#define REGCACHE_FLAT 1
#define __user
#define IS_ALIGNED(x, a) (((x) & ((a) - 1)) == 0)
#define dev_dbg(...) ((void)0)
#define dev_info(...) ((void)0)
#define trace_regmap_reg_read(...) ((void)0)
#define WARN_ON(x) do { if (x) fail("upstream WARN_ON"); } while (0)

static _Noreturn void fail(const char *reason) {
    fprintf(stderr, "native shim: %s\n", reason);
    exit(3);
}

/* Real native mutexes plus explicit accounting detect invalid shim schedules.
 * Kernel scheduling, lockdep and concurrent IRQ threads are not simulated. */
struct mutex { pthread_mutex_t native; int held, acquisitions, releases; };
static void mutex_init(struct mutex *m) {
    memset(m, 0, sizeof(*m));
    if (pthread_mutex_init(&m->native, NULL)) fail("mutex init");
}
static void mutex_lock(struct mutex *m) {
    if (m->held) fail("recursive lock");
    if (pthread_mutex_lock(&m->native)) fail("mutex lock");
    m->held = 1;
    ++m->acquisitions;
}
static void mutex_unlock(struct mutex *m) {
    if (!m->held) fail("unbalanced unlock");
    m->held = 0;
    ++m->releases;
    if (pthread_mutex_unlock(&m->native)) fail("mutex unlock");
}
static void native_lock(void *arg) { mutex_lock(arg); }
static void native_unlock(void *arg) { mutex_unlock(arg); }

struct list_head { struct list_head *next, *prev; };
static void INIT_LIST_HEAD(struct list_head *h) { h->next = h->prev = h; }
static bool list_empty(struct list_head *h) { return h->next == h; }
static void list_add_tail(struct list_head *n, struct list_head *h) {
    n->prev = h->prev; n->next = h; h->prev->next = n; h->prev = n;
}
static void list_del(struct list_head *n) {
    n->prev->next = n->next; n->next->prev = n->prev;
}
#define list_entry(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define list_first_entry(h, t, m) list_entry((h)->next, t, m)
#define list_for_each_entry(p, h, m) \
    for (struct list_head *cursor_ = (h)->next; \
         cursor_ != (h) && ((p) = list_entry(cursor_, __typeof__(*(p)), m), 1); \
         cursor_ = cursor_->next)
static void *kmalloc(size_t n, int flags) { (void)flags; return malloc(n); }
static void *kzalloc(size_t n, int flags) { (void)flags; return calloc(1, n); }
static void kfree(void *p) { free(p); }
static int copy_to_user(void *dst, const void *src, size_t n) {
    memcpy(dst, src, n); return 0;
}

struct device;
struct regmap_range { unsigned range_min, range_max; };
struct regmap_access_table {
    const struct regmap_range *yes_ranges; unsigned n_yes_ranges;
    const struct regmap_range *no_ranges; unsigned n_no_ranges;
};
struct reg_default { unsigned reg, def; };
struct regmap_debugfs_off_cache {
    struct list_head list;
    loff_t min, max;
    unsigned base_reg, max_reg;
};
struct regmap {
    unsigned max_register, reg_stride;
    struct { void *format_write; unsigned val_bytes; } format;
    struct device *dev;
    int (*reg_read)(void *, unsigned, unsigned *);
    bool (*readable_reg)(struct device *, unsigned);
    bool (*precious_reg)(struct device *, unsigned);
    bool (*volatile_reg)(struct device *, unsigned);
    const struct regmap_access_table *rd_table, *precious_table, *volatile_table;
    int cache_type; void *cache_ops;
    bool cache_bypass, cache_only;
    void (*lock)(void *); void (*unlock)(void *); void *lock_arg;
    struct mutex cache_lock, bus_lock;
    struct list_head debugfs_off_cache;
    unsigned debugfs_reg_len, debugfs_val_len, debugfs_tot_len;
    unsigned flat_cache[11]; bool cache_valid[11];
};
struct gpio_chip {
    void *parent; int ngpio; struct { void *domain; } irq;
};
struct mcp23s08 {
    struct mutex lock; int cached_gpio; unsigned irq_rise, irq_fall, reg_shift;
    struct gpio_chip chip; struct regmap *regmap;
};
static int regcache_read(struct regmap *, unsigned, unsigned *);
static int regcache_write(struct regmap *, unsigned, unsigned);
static void *_regmap_map_get_context(struct regmap *map) { return map; }
static bool regmap_should_log(struct regmap *map) { (void)map; return false; }

/* Generated includes retain the exact upstream function bytes. */
#include "declarations.inc"
#include "regmap.inc"

/* Bounded REGCACHE_FLAT behavior: declared defaults and one configured GPINTEN
 * entry are present; volatile registers always miss; no writes occur during
 * this workload. This is intentionally not the complete regcache subsystem. */
static int regcache_read(struct regmap *map, unsigned reg, unsigned *val) {
    if (reg > map->max_register || reg % 2 || regmap_volatile(map, reg)
        || !map->cache_valid[reg / 2]) return -ENOENT;
    *val = map->flat_cache[reg / 2];
    return 0;
}
static int regcache_write(struct regmap *map, unsigned reg, unsigned val) {
    if (reg > map->max_register || reg % 2) return -EINVAL;
    if (!regmap_volatile(map, reg)) {
        map->flat_cache[reg / 2] = val; map->cache_valid[reg / 2] = true;
    }
    return 0;
}

static unsigned gpio_value, capture_value, pending_irq, delivered, event_count;
static int transport_stdio, clearing_model, read_count;
static const char *phase = "setup";
static int device_read(void *context, unsigned reg, unsigned *val) {
    (void)context;
    unsigned before = pending_irq;
    ++read_count;
    if (transport_stdio) {
        unsigned a, b, after; char response[128], junk;
        printf("{\"kind\":\"bus_read_request\",\"phase\":\"%s\","
               "\"register\":%u,\"count\":2}\n", phase, reg);
        fflush(stdout);
        if (!fgets(response, sizeof(response), stdin)
            || sscanf(response, "%u %u %u %c", &a, &b, &after, &junk) != 3
            || a > 255 || b > 255 || after > 1) fail("invalid transport reply");
        *val = a | (b << 8);
        pending_irq = after;
    } else {
        switch (reg) {
        case MCP_INTF << 1: *val = pending_irq; break;
        case MCP_INTCAP << 1: *val = capture_value; break;
        case MCP_GPIO << 1: *val = gpio_value; break;
        default: fail("unexpected uncached register");
        }
        if (clearing_model && (reg == (MCP_INTCAP << 1) || reg == (MCP_GPIO << 1)))
            pending_irq = 0;
    }
    printf("{\"kind\":\"bus_read\",\"phase\":\"%s\",\"register\":%u,"
           "\"value\":%u,\"bytes\":[%u,%u],\"irq_before\":%u,\"irq_after\":%u}\n",
           phase, reg, *val, *val & 255, *val >> 8, before, pending_irq);
    return 0;
}
static unsigned irq_find_mapping(void *domain, int pin) {
    (void)domain; return (unsigned)pin + 100;
}
static void handle_nested_irq(unsigned irq) {
    if (irq != 100) fail("unexpected child IRQ");
    ++delivered;
    printf("{\"kind\":\"notification\",\"phase\":\"%s\",\"pin\":0}\n", phase);
}
#include "debugfs.inc"
#include "driver.inc"

static void print_locks(struct regmap *map, struct mcp23s08 *mcp) {
    printf("\"lock_held\":[%d,%d,%d],\"lock_acquisitions\":[%d,%d,%d],"
           "\"lock_releases\":[%d,%d,%d]",
           mcp->lock.held, map->cache_lock.held, map->bus_lock.held,
           mcp->lock.acquisitions, map->cache_lock.acquisitions, map->bus_lock.acquisitions,
           mcp->lock.releases, map->cache_lock.releases, map->bus_lock.releases);
}
int main(int argc, char **argv) {
    if (argc != 6) return 2;
    int fixed = !strcmp(argv[1], "fixed");
    if (!fixed && strcmp(argv[1], "old")) return 2;
    int dump = !strcmp(argv[2], "dump");
    if (!dump && strcmp(argv[2], "no_dump")) return 2;
    int event = !strcmp(argv[3], "event");
    if (!event && strcmp(argv[3], "no_event")) return 2;
    transport_stdio = !strcmp(argv[4], "stdio");
    if (!transport_stdio && strcmp(argv[4], "native")) return 2;
    clearing_model = !strcmp(argv[5], "read_clears_irq");
    if (!clearing_model && strcmp(argv[5], "nonclearing_mock")) return 2;
    struct regmap map = {0};
    struct mcp23s08 mcp = {0};
    mutex_init(&map.cache_lock); mutex_init(&map.bus_lock); mutex_init(&mcp.lock);
    INIT_LIST_HEAD(&map.debugfs_off_cache);
    map.max_register = MCP_OLAT << 1; map.reg_stride = 2;
    map.format.val_bytes = 2; map.reg_read = device_read;
    map.precious_table = fixed ? &mcp23x17_fixed_precious_table : &mcp23x17_old_precious_table;
    map.volatile_table = &mcp23x17_volatile_table;
    map.cache_type = REGCACHE_FLAT; map.cache_ops = &map;
    map.lock = native_lock; map.unlock = native_unlock; map.lock_arg = &map.bus_lock;
    for (size_t i = 0; i < sizeof(mcp23x17_defaults) / sizeof(mcp23x17_defaults[0]); ++i) {
        unsigned reg = mcp23x17_defaults[i].reg;
        map.flat_cache[reg / 2] = mcp23x17_defaults[i].def;
        map.cache_valid[reg / 2] = true;
    }
    /* Configuration has completed before event injection: only GPA0 enabled;
     * INTCON=0, IOCON BANK=0/SEQOP=0, all other pins unchanged. */
    map.flat_cache[MCP_GPINTEN] = 1;
    mcp.regmap = &map; mcp.reg_shift = 1; mcp.chip.ngpio = 16; mcp.irq_rise = 1;
    if (event) {
        gpio_value = capture_value = pending_irq = event_count = 1;
        puts("{\"kind\":\"input_event\",\"pin\":0,\"gpio\":1,\"capture\":1,\"irq_pending\":1}");
    }
    if (dump) {
        char output[4096] = {0}; loff_t position = 0;
        phase = "dump";
        ssize_t count = regmap_read_debugfs(&map, 0, map.max_register, output,
                                          sizeof(output), &position);
        if (count < 0 || count != position) fail("debugfs read failed");
        /* Hex encodes authentic debugfs bytes without a JSON string escape shim. */
        printf("{\"kind\":\"dump_output\",\"count\":%zd,\"hex\":\"", count);
        for (ssize_t i = 0; i < count; ++i) printf("%02x", (unsigned char)output[i]);
        printf("\",\"irq_pending\":%u}\n", pending_irq);
    }
    unsigned after_dump_irq = pending_irq;
    /* Explicit delayed service opportunity: a thread queued by the event may
     * still run after the diagnostic read has deasserted the line. No event
     * controls also exercise the handler's spurious-invocation behavior. */
    phase = "handler";
    if (mcp23s08_irq(0, &mcp) != IRQ_HANDLED) fail("handler return");
    regmap_debugfs_free_dump_cache(&map);
    printf("{\"kind\":\"summary\",\"variant\":\"%s\",\"dump\":%d,\"events\":%u,"
           "\"after_dump_irq\":%u,\"delivered\":%u,\"irq_pending\":%u,\"reads\":%d,",
           argv[1], dump, event_count, after_dump_irq, delivered, pending_irq, read_count);
    print_locks(&map, &mcp);
    printf("}\n");
    for (int i = 0; i < 3; ++i) {
        struct mutex *m = i == 0 ? &mcp.lock : i == 1 ? &map.cache_lock : &map.bus_lock;
        if (m->held || m->acquisitions != m->releases) fail("mutex not released");
        if (pthread_mutex_destroy(&m->native)) fail("mutex destroy");
    }
    return 0;
}
