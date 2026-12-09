# SPDX-License-Identifier: GPL-2.0-only
"""Bounded native-C feasibility check; not a Linux or ASIC reproduction.

Uses an offline, hash-pinned Linux source cache. The exact IRQ handler is
compiled unchanged with a register-level shim. Generated driver excerpts and
binaries remain GPL-2.0-only Linux derivatives in the local output directory.
No upstream source is embedded in this launcher. See the frozen JSON plan.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
PLAN = Path(__file__).with_name("mcp23017_irq_preflight_plan.json")
SOURCES = {
    "old": ("linux-old.c", "2169d84cd90e4c9278962098188886a198b220aad6e74e9ae0cd970e2124c6e3"),
    "race_fix": ("linux-race-fix.c", "d393d4293f8b560662884cf8058f6c7354568167c5476947799a2082bd881bfa"),
    "complete_fix": ("linux-complete-fix.c", "a97d31530c474c17ee28d983740322c5c357e5a58be8bd2ed3bf30574004b884"),
}

SHIM = r'''
// SPDX-License-Identifier: GPL-2.0-only
/* Native shim for a GPL-2.0-only Linux handler excerpt. Not a kernel build.
 * Register reads here are atomic 16-bit abstractions, not I2C transactions.
 * Only GPA0 input, change detection, active-low level IRQ, and rising delivery
 * are modeled. GPB and all other inputs remain zero. */
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int irqreturn_t;
#define IRQ_HANDLED 1
#define BIT(i) (1U << (i))
#define MCP_DEFVAL 0x03
#define MCP_INTCON 0x04
#define MCP_INTF 0x07
#define MCP_INTCAP 0x08
#define MCP_GPIO 0x09
#define dev_dbg(...) ((void)0)
struct gpio_chip {
    void *parent;
    int ngpio;
    struct { void *domain; } irq;
};
struct mcp23s08 {
    int lock;
    int cached_gpio;
    unsigned irq_rise, irq_fall;
    struct gpio_chip chip;
};
static int gpio_value, capture_value, pending_irq, delivered, injected;
static int invocation, read_number, clearing_model, condition;
static const char *names[] = {
    "no_event", "before_handler", "after_intf_snapshot", "after_first_handler"
};
static void mutex_lock(int *lock) {
    if (*lock) { fputs("attempted recursive lock\n", stderr); exit(3); }
    *lock = 1;
}
static void mutex_unlock(int *lock) {
    if (!*lock) { fputs("unbalanced unlock\n", stderr); exit(3); }
    *lock = 0;
}
static void input_event(void) {
    if (injected) { fputs("duplicate event\n", stderr); exit(3); }
    injected = 1;
    gpio_value = capture_value = pending_irq = 1;
    printf("{\"kind\":\"input_event\",\"invocation\":%d,\"after_read\":%d}\n",
           invocation, read_number);
}
static int mcp_read(struct mcp23s08 *mcp, unsigned reg, int *value) {
    (void)mcp;
    const char *name;
    int before = pending_irq;
    ++read_number;
    switch (reg) {
    case MCP_INTF: *value = pending_irq; name = "INTF"; break;
    case MCP_INTCAP: *value = capture_value; name = "INTCAP"; break;
    case MCP_GPIO: *value = gpio_value; name = "GPIO"; break;
    case MCP_INTCON: *value = 0; name = "INTCON"; break;
    case MCP_DEFVAL: *value = 0; name = "DEFVAL"; break;
    default: fputs("unsupported register\n", stderr); exit(3);
    }
    if (clearing_model && (reg == MCP_INTCAP || reg == MCP_GPIO)) pending_irq = 0;
    printf("{\"kind\":\"read\",\"invocation\":%d,\"number\":%d,"
           "\"register\":\"%s\",\"value\":%d,\"irq_before\":%d,\"irq_after\":%d}\n",
           invocation, read_number, name, *value, before, pending_irq);
    /* Event occurs after INTF was sampled but before the handler proceeds.
     * This is an ordering witness, not a claim about nanosecond pin timing. */
    if (condition == 2 && reg == MCP_INTF && !injected) input_event();
    return 0;
}
static unsigned irq_find_mapping(void *domain, int pin) {
    (void)domain;
    return (unsigned)pin + 100;
}
static void handle_nested_irq(unsigned irq) {
    if (irq != 100) { fputs("unexpected child IRQ\n", stderr); exit(3); }
    ++delivered;
    printf("{\"kind\":\"notification\",\"invocation\":%d,\"pin\":0}\n", invocation);
}
#include "handler.inc"
int main(int argc, char **argv) {
    if (argc != 3) return 2;
    for (condition = 0; condition < 4; ++condition)
        if (!strcmp(argv[1], names[condition])) break;
    if (condition == 4) return 2;
    if (!strcmp(argv[2], "read_clears_irq")) clearing_model = 1;
    else if (strcmp(argv[2], "nonclearing_mock")) return 2;
    struct mcp23s08 mcp = {0};
    mcp.chip.ngpio = 16;
    mcp.irq_rise = 1;
    if (condition == 1) input_event();
    /* First call intentionally permits the documented spurious invocation.
     * A second call occurs only while level IRQ is pending and the lock is
     * available. Two calls are enough for the declared witness; no infinite
     * IRQ loop or invented recovery from the leaked mutex is simulated. */
    int calls = 0, first_delivered = 0, first_pending = 0;
    for (invocation = 1; invocation <= 2; ++invocation) {
        if (invocation == 2 && (!pending_irq || mcp.lock)) break;
        int ret = mcp23s08_irq(0, &mcp);
        if (ret != IRQ_HANDLED) return 3;
        ++calls;
        printf("{\"kind\":\"return\",\"invocation\":%d,\"delivered\":%d,"
               "\"irq\":%d,\"lock\":%d,\"cached_gpio\":%d}\n",
               invocation, delivered, pending_irq, mcp.lock, mcp.cached_gpio);
        if (invocation == 1) {
            first_delivered = delivered;
            first_pending = pending_irq;
            if (condition == 3) input_event();
        }
    }
    printf("{\"kind\":\"summary\",\"calls\":%d,\"delivered\":%d,\"irq\":%d,"
           "\"lock\":%d,\"first_delivered\":%d,\"first_irq\":%d,\"events\":%d}\n",
           calls, delivered, pending_irq, mcp.lock, first_delivered, first_pending, injected);
    return 0;
}
'''


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if (ROOT / "build").resolve() not in output.parents:
        parser.error("Use a fresh output directory inside this repository's build/")
    source_dir = args.source_dir.resolve()
    license_bytes = (source_dir / "Linux-GPL-2.0.txt").read_bytes()
    if sha(license_bytes) != "f6b78c087c3ebdf0f3c13415070dd480a3f35d8fc76f3d02180a407c1c812f79":
        raise ValueError("Linux GPL license hash mismatch")
    plan_bytes = PLAN.read_bytes()
    plan = json.loads(plan_bytes)
    compiler = shutil.which("cc")
    if compiler is None:
        parser.error("A local C compiler named cc is required")
    # Validate all inputs before creating an output or executing source code.
    inputs = {}
    for variant, (filename, digest) in SOURCES.items():
        raw = (source_dir / filename).read_bytes()
        if sha(raw) != digest:
            raise ValueError("Source hash mismatch: " + filename)
        source = raw.decode("utf-8")
        matches = list(re.finditer(
            r"^static irqreturn_t mcp23s08_irq\(int irq, void \*data\)\n\{.*?^\}\n",
            source, re.M | re.S))
        if len(matches) != 1:
            raise ValueError("Expected one exact IRQ handler: " + filename)
        inputs[variant] = (raw, matches[0].group(0).encode("utf-8"))
    output.mkdir(parents=True, exist_ok=False)
    (output / "plan.json").write_bytes(plan_bytes)
    (output / "launcher.py").write_bytes(Path(__file__).read_bytes())
    (output / "shim.c").write_text(SHIM)
    (output / "LICENSE.GPL-2.0").write_bytes(license_bytes)
    report = {
        "schema": plan["schema"], "scope": plan["scope"],
        "plan_sha256": sha(plan_bytes), "launcher_sha256": sha(Path(__file__).read_bytes()),
        "shim_sha256": sha(SHIM.encode()),
        "license_sha256": sha(license_bytes),
        "compiler": subprocess.check_output([compiler, "--version"], text=True, timeout=10),
        "variants": {}, "cases": [], "checks": [],
        "comparative_advantage_established": False, "rtl_tested": False,
    }
    traces = {}
    for variant, (raw, exact) in inputs.items():
        directory = output / variant
        directory.mkdir()
        (directory / "source.c").write_bytes(raw)
        (directory / "handler.inc").write_bytes(exact)
        (directory / "ATTRIBUTION.txt").write_text(
            "Exact unmodified mcp23s08_irq excerpt from Linux drivers/pinctrl/"
            "pinctrl-mcp23s08.c; SPDX-License-Identifier: GPL-2.0-only.\n"
            "The source file and its revision are identified by the input manifest.\n"
            "Compiled with a local native shim, not the Linux kernel.\n")
        binary = directory / "handler"
        command = [compiler, "-std=c99", "-O0", "-Wall", "-Wextra", "-Werror",
                   "-Wno-unused-parameter", "-I", str(directory), str(output / "shim.c"),
                   "-o", str(binary)]
        compiled = subprocess.run(command, capture_output=True, text=True, timeout=30)
        (directory / "compile.log").write_text(compiled.stdout + compiled.stderr)
        compiled.check_returncode()
        report["variants"][variant] = {
            "source_sha256": sha(raw), "handler_sha256": sha(exact),
            "binary_sha256": sha(binary.read_bytes()), "command": command,
        }
        for condition in plan["conditions"]:
            for model in plan["models"]:
                key = (variant, condition, model)
                run = subprocess.run([str(binary), condition, model], capture_output=True,
                                     text=True, timeout=5)
                name = condition + "-" + model + ".jsonl"
                (directory / name).write_text(run.stdout)
                (directory / (name + ".stderr")).write_text(run.stderr)
                run.check_returncode()
                rows = [json.loads(line) for line in run.stdout.splitlines()]
                assert rows[-1]["kind"] == "summary"
                traces[key] = rows
                report["cases"].append(dict(variant=variant, condition=condition, model=model,
                    trace=str((directory / name).relative_to(output)),
                    trace_sha256=sha(run.stdout.encode()), summary=rows[-1]))

    def check(name, actual, expected):
        report["checks"].append(dict(name=name, actual=actual, expected=expected,
                                     passed=actual == expected))

    def summary(variant, condition, model="read_clears_irq"):
        return traces[(variant, condition, model)][-1]

    late = "after_intf_snapshot"
    for variant in ("old", "complete_fix"):
        for condition, notifications in (("no_event", 0), ("before_handler", 1),
                                          ("after_first_handler", 1)):
            row = summary(variant, condition)
            check(variant + ":" + condition, [row["delivered"], row["irq"], row["lock"]],
                  [notifications, 0, 0])
    row = summary("old", late)
    check("old loses the late event", [row["delivered"], row["irq"], row["lock"]], [0, 0, 0])
    row = summary("complete_fix", late)
    check("complete fix preserves then delivers", [row["first_delivered"], row["first_irq"],
          row["calls"], row["delivered"], row["irq"], row["lock"]], [0, 1, 2, 1, 0, 0])
    for condition in ("no_event", late, "after_first_handler"):
        check("intermediate fix leaks lock:" + condition,
              summary("race_fix", condition)["lock"], 1)
    model_reads = [[r for r in traces[("old", late, model)]
                    if r["kind"] == "read" and r["invocation"] == 1]
                   for model in plan["models"]]
    check("same first-invocation replies", [(r["register"], r["value"]) for r in model_reads[0]],
          [(r["register"], r["value"]) for r in model_reads[1]])
    diffs = [a["register"] for a, b in zip(*model_reads)
             if a["irq_after"] != b["irq_after"]]
    check("first effect disagreement is INTCAP", diffs[0] if diffs else None, "INTCAP")
    row = summary("old", late, "nonclearing_mock")
    check("nonclearing mock does not repair the driver",
          [row["calls"], row["delivered"], row["irq"]], [2, 0, 1])
    report["passed"] = all(item["passed"] for item in report["checks"])
    report["case_count"] = len(report["cases"])
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"passed": report["passed"], "cases": report["case_count"],
                      "checks": len(report["checks"]), "report": str(output / "report.json")}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
