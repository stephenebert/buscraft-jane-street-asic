// SPDX-License-Identifier: GPL-2.0-only
/* Bounded standalone port for an external I2C/IRQ HAL. Generated includes are
 * unchanged, hash-pinned Linux functions. Cache configuration, allocation,
 * user copies and lock accounting are explicit single-thread shims.
 * Derived in part from experiments/mcp23017_debugfs_shim.c (same license).
 * No kernel, concurrent IRQ scheduler, synthetic device, or I2C controller
 * implementation is embedded here. Only the callbacks supply wire results.
 */
#include "controller_linux.h"
#include <errno.h>
#include <setjmp.h>
#include <stdio.h>
#include <string.h>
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
#define WARN_ON(x) do { if (x) fail(MCP_CONTROLLER_INTERNAL); } while (0)
static _Noreturn void fail(mcp_controller_error error);

/* Interrupts are disabled and core1 is unused by the board wrapper. These
 * account for upstream lock operations; they are not kernel mutexes. */
struct mutex { int held, acquisitions, releases; };
static void mutex_init(struct mutex *m) { memset(m, 0, sizeof(*m)); }
static void mutex_lock(struct mutex *m) {
    if (m->held) fail(MCP_CONTROLLER_LOCK);
    m->held = 1; ++m->acquisitions;
}
static void mutex_unlock(struct mutex *m) {
    if (!m->held) fail(MCP_CONTROLLER_LOCK);
    m->held = 0; ++m->releases;
}
static void native_lock(void *arg) { mutex_lock(arg); }
static void native_unlock(void *arg) { mutex_unlock(arg); }

/* Fixed allocation budget: dump buffer plus at most two offset-cache ranges.
 * All storage is released together after any aborted invocation. */
static union { max_align_t alignment; unsigned char bytes[128]; } pool[4];
static bool allocated[4];
static void *kmalloc(size_t n, int flags) {
    (void)flags;
    if (n > sizeof(pool[0].bytes)) return NULL;
    for (unsigned i=0; i<4; ++i) if (!allocated[i]) {
        allocated[i]=true; return pool[i].bytes;
    }
    return NULL;
}
static void *kzalloc(size_t n, int flags) {
    void *p=kmalloc(n,flags); if (p) memset(p,0,n); return p;
}
static void kfree(void *p) {
    if (!p) return;
    for (unsigned i=0; i<4; ++i) if (p==pool[i].bytes) {
        if (!allocated[i]) fail(MCP_CONTROLLER_INTERNAL);
        allocated[i]=false; return;
    }
    fail(MCP_CONTROLLER_INTERNAL);
}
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
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wsign-compare"
#pragma GCC diagnostic ignored "-Wunused-parameter"
#include "declarations.inc"
#include "regmap.inc"
#pragma GCC diagnostic pop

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

static struct {
    bool active;
    unsigned phase;
    jmp_buf abort;
    mcp_controller_hal hal;
    mcp_controller_result *result;
    struct regmap map;
    struct mcp23s08 mcp;
} invocation;

static _Noreturn void fail(mcp_controller_error error) {
    if (invocation.result->error == MCP_CONTROLLER_OK) invocation.result->error=error;
    longjmp(invocation.abort, 1);
}
static int irq_sample(void) {
    int irq=invocation.hal.irq_pending(invocation.hal.context);
    if (irq!=0 && irq!=1) fail(MCP_CONTROLLER_IRQ_SAMPLE);
    return irq;
}
static int device_read(void *context, unsigned reg, unsigned *value) {
    (void)context;
    mcp_controller_result *r=invocation.result;
    if (r->error!=MCP_CONTROLLER_OK) return -EIO;
    if (r->read_count==MCP_CONTROLLER_MAX_READS) fail(MCP_CONTROLLER_READ_LIMIT);
    if (reg>0xff) fail(MCP_CONTROLLER_INTERNAL);
    mcp_controller_read *read=&r->reads[r->read_count++];
    read->physical_register=(uint8_t)reg; read->phase=(uint8_t)invocation.phase;
    read->irq_before=irq_sample();
    read->transport_result=invocation.hal.read16(invocation.hal.context, (uint8_t)reg, read->bytes);
    read->irq_after=irq_sample();
    if (read->transport_result!=0) {
        r->error=MCP_CONTROLLER_TRANSPORT;
        return -EIO;
    }
    *value=(unsigned)read->bytes[0] | ((unsigned)read->bytes[1]<<8);
    read->complete=true;
    return 0;
}
static unsigned irq_find_mapping(void *domain, int pin) {
    (void)domain; return (unsigned)pin+100;
}
static void handle_nested_irq(unsigned irq) {
    if (irq!=100) fail(MCP_CONTROLLER_INTERNAL);
    ++invocation.result->delivered;
}
/* These warnings originate in the unchanged upstream excerpts. Keep the
 * project HAL/cache/lock code under the build's full -Wextra -Werror checks. */
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wsign-compare"
#pragma GCC diagnostic ignored "-Wunused-parameter"
#include "debugfs.inc"
#pragma GCC diagnostic ignored "-Wpointer-sign"
#include "driver.inc"
#pragma GCC diagnostic pop

bool mcp_controller_run(const mcp_controller_hal *hal, bool fixed, bool dump,
                        bool event_expected, mcp_controller_result *result) {
    if (!result) return false;
    memset(result,0,sizeof(*result));
    result->fixed=fixed; result->dump=dump; result->event_expected=event_expected;
    result->initial_irq=result->after_dump_irq=result->final_irq=-1;
    if (!hal || !hal->read16 || !hal->irq_pending || invocation.active) {
        result->error=MCP_CONTROLLER_ARGUMENT; return false;
    }
    memset(&invocation,0,sizeof(invocation)); memset(allocated,0,sizeof(allocated));
    invocation.active=true; invocation.hal=*hal; invocation.result=result;
    struct regmap *map=&invocation.map;
    struct mcp23s08 *mcp=&invocation.mcp;
    mutex_init(&map->cache_lock); mutex_init(&map->bus_lock); mutex_init(&mcp->lock);
    INIT_LIST_HEAD(&map->debugfs_off_cache);
    map->max_register=MCP_OLAT<<1; map->reg_stride=2;
    map->format.val_bytes=2; map->reg_read=device_read;
    map->precious_table=fixed ? &mcp23x17_fixed_precious_table : &mcp23x17_old_precious_table;
    map->volatile_table=&mcp23x17_volatile_table;
    map->cache_type=REGCACHE_FLAT; map->cache_ops=map;
    map->lock=native_lock; map->unlock=native_unlock; map->lock_arg=&map->bus_lock;
    for (size_t i=0;i<sizeof(mcp23x17_defaults)/sizeof(mcp23x17_defaults[0]);++i) {
        unsigned reg=mcp23x17_defaults[i].reg;
        map->flat_cache[reg/2]=mcp23x17_defaults[i].def;
        map->cache_valid[reg/2]=true;
    }
    /* Board host performs equivalent model setup before trigger. Configuration
     * has completed; this bounded workload does not execute Linux probe code. */
    map->flat_cache[MCP_GPINTEN]=1;
    mcp->regmap=map; mcp->reg_shift=1; mcp->chip.ngpio=16; mcp->irq_rise=1;
    if (!setjmp(invocation.abort)) {
        result->initial_irq=irq_sample();
        if (result->initial_irq!=(int)event_expected) fail(MCP_CONTROLLER_INITIAL_IRQ);
        if (dump) {
            loff_t position=0;
            invocation.phase=1;
            ssize_t count=regmap_read_debugfs(map,0,map->max_register,result->dump_bytes,
                                             sizeof(result->dump_bytes),&position);
            if (count<0 || count!=position) fail(MCP_CONTROLLER_INTERNAL);
            result->dump_count=(size_t)count;
        }
        result->after_dump_irq=irq_sample();
        /* An explicitly delayed queued handler runs once even if the dump
         * consumed its event. No-event control invokes the spurious path. */
        invocation.phase=2;
        if (mcp23s08_irq(0,mcp)!=IRQ_HANDLED) fail(MCP_CONTROLLER_INTERNAL);
        result->final_irq=irq_sample();
        regmap_debugfs_free_dump_cache(map);
        result->complete=result->error==MCP_CONTROLLER_OK;
    }
    for (int i=0;i<3;++i) {
        struct mutex *m=i==0 ? &mcp->lock : i==1 ? &map->cache_lock : &map->bus_lock;
        result->lock_held[i]=m->held;
        result->lock_acquisitions[i]=m->acquisitions;
        result->lock_releases[i]=m->releases;
        if (m->held || m->acquisitions!=m->releases) {
            if (result->error==MCP_CONTROLLER_OK) result->error=MCP_CONTROLLER_LOCK;
            result->complete=false;
        }
    }
    memset(allocated,0,sizeof(allocated));
    invocation.active=false;
    return result->complete;
}

const char *mcp_controller_error_name(mcp_controller_error error) {
    static const char *names[]={"none","invalid_argument","initial_irq_mismatch","transport",
        "irq_sample","lock","internal","read_limit"};
    return (unsigned)error<sizeof(names)/sizeof(names[0]) ? names[error] : "unknown";
}
