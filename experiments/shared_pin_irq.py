#!/usr/bin/env python3
"""Exercise two actual Linux IRQ handlers in a bounded pin/IRQ model.

This is not a Linux boot, an ADC model, or a physical-board reproduction.
The pinned GPL-2.0 kernel sources are fetched into ignored build storage.
Only the handler name is changed before compilation against small API stubs.
Run: python3 experiments/shared_pin_irq.py
"""

import ctypes
import hashlib
import itertools
import json
from pathlib import Path
import platform
import re
import subprocess
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "alias-bug-sources"
SOURCES = {
    "before": ("fa6068fb7828b5778cf7d5905c4d8c05e6f231ac",
               "5e65e100d2aa17e4ac1d28986a31a8509aa8772426b7ef59c6c6320d8f5b5190"),
    "after": ("a87ef09b1fdf75fdc2d6b386ff23a35589173055",
              "b4efc10bf7216593c59e41912a9c9fa04e38ac33df2fd36f8f9db5111ddf57f5"),
}
STUBS = r"""
#include <stdbool.h>
typedef int irqreturn_t;
enum { IRQ_NONE = 0, IRQ_HANDLED = 1 };
struct gpio_desc { int physical_level; };
struct ad_sigma_delta {
    int completion;
    bool irq_dis;
    void *trig;
    struct gpio_desc *rdy_gpiod;
};
static int calls;
static void complete(int *p) { ++*p; calls = calls * 10 + 1; }
static void disable_irq_nosync(int irq) { (void)irq; calls = calls * 10 + 2; }
static void iio_trigger_poll(void *p) { (void)p; calls = calls * 10 + 3; }
static int gpiod_get_value(struct gpio_desc *p) { return !p->physical_level; }
"""
WRAPPER = r"""
int invoke(int patched, int has_gpio, int physical_level) {
    struct gpio_desc gpio = {physical_level};
    struct ad_sigma_delta state = {0, false, 0, has_gpio ? &gpio : 0};
    calls = 0;
    int rc = patched ? handler_after(7, &state) : handler_before(7, &state);
    if (rc == IRQ_HANDLED && state.completion == 1 && state.irq_dis && calls == 123)
        return 1;
    if (rc == IRQ_NONE && state.completion == 0 && !state.irq_dis && calls == 0)
        return 0;
    return -1;
}
"""


def build_handlers():
    BUILD.mkdir(parents=True, exist_ok=True)
    functions = []
    provenance = {}
    name = "ad_sd_data_rdy_trig_poll"
    for label, (commit, expected_hash) in SOURCES.items():
        url = ("https://raw.githubusercontent.com/torvalds/linux/" + commit
               + "/drivers/iio/adc/ad_sigma_delta.c")
        path = BUILD / (label + ".c")
        if not path.exists():
            with urllib.request.urlopen(url, timeout=30) as response:
                payload = response.read()
            if hashlib.sha256(payload).hexdigest() != expected_hash:
                raise RuntimeError("Downloaded kernel source hash mismatch: " + label)
            path.write_bytes(payload)
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != expected_hash:
            raise RuntimeError("Cached kernel source hash mismatch: " + label)
        matches = re.findall(r"^static irqreturn_t " + name + r"\([^\n]*\)\n\{.*?^\}",
                             payload.decode(), re.M | re.S)
        if len(matches) != 1:
            raise RuntimeError("Expected exactly one kernel IRQ handler")
        functions.append(matches[0].replace(name, "handler_" + label, 1))
        provenance[label] = {"commit": commit, "url": url, "sha256": expected_hash}
    c_path = BUILD / "handlers.c"
    c_path.write_text("// SPDX-License-Identifier: GPL-2.0-only\n"
                      + STUBS + "\n".join(functions) + WRAPPER)
    library = BUILD / "handlers.so"
    subprocess.run(["cc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-fPIC",
                    "-shared", str(c_path), "-o", str(library)], check=True)
    dll = ctypes.CDLL(str(library))
    dll.invoke.argtypes = [ctypes.c_int] * 3
    dll.invoke.restype = ctypes.c_int
    return dll.invoke, provenance


def payload_levels(word):
    """Ordinary MSB-first serializer, one bit per pair of abstract slots."""
    return [(2 * index + 1, (word >> (23 - index)) & 1)
            for index in range(24)]


def run_case(invoke, word, wiring, policy, driver, timing, keep_trace=False):
    # Prior conversion has been signaled/acknowledged. Its 24-bit value is now
    # read with IRQ masked and pending cleared, CS=0, CS_EN=0. Start DOUT/RDY=0.
    # Payload sample edges are 2,4,...,48. At 49 the line has returned high.
    # Slots express ordering only, not nanoseconds or ASIC instruction cycles.
    events = [(t, "payload", level) for t, level in payload_levels(word)]
    events += [(49, "read_complete", 1), (52, "enable", 0)]
    if timing != "never":
        events.append((50 if timing == "before_enable" else 54, "ready", 0))
    level, pending, enabled, ready = 0, False, False, False
    accepted, rejected, trace = [], [], []
    spi_bits = []

    def record(t, kind, **values):
        if keep_trace:
            trace.append(dict(slot=t, event=kind, **values))

    for t, kind, value in sorted(events):
        if kind == "enable":
            enabled = True
            record(t, kind, pending=pending, gpio_level=level)
        else:
            if kind == "payload":
                spi_bits.append(value)
                pin_value = value if wiring == "shared" else 0
            elif kind == "read_complete":
                pin_value = 1
            else:
                ready = True
                pin_value = 0
            falling = level == 1 and pin_value == 0
            level = pin_value
            if falling and (enabled or policy == "latch_masked"):
                pending = True
            record(t, kind, gpio_level=level, falling=falling, pending=pending)
        if enabled and pending:
            # Ideal edge controller acknowledges its pending bit on entry.
            # No concurrency or Linux IRQ-framework scheduling is modeled.
            pending = False
            action = invoke(driver != "old", driver == "checked", level)
            assert action in (0, 1)
            if action:
                accepted.append({"slot": t, "conversion_ready": ready})
                enabled = False
            else:
                rejected.append(t)
            record(t, "handler", action="accept" if action else "reject",
                   conversion_ready=ready, gpio_level=level)
    decoded = sum(bit << (23 - i) for i, bit in enumerate(spi_bits))
    assert decoded == word
    return {"supplied_word": "%06x" % decoded, "accepted": accepted,
            "rejected_at": rejected,
            "premature": any(not item["conversion_ready"] for item in accepted),
            "valid_completion": any(item["conversion_ready"] for item in accepted),
            "no_valid_completion_in_trace": timing != "never" and not any(
                item["conversion_ready"] for item in accepted),
            "trace": trace}


def check_closed_form(result, word, wiring, policy, driver, timing):
    # Independent summary: starting low, a 1 followed later by a 0 is the
    # only way this payload contributes a falling edge. End-of-read is rising.
    bits = format(word, "024b")
    data_edge = "10" in bits
    stale = wiring == "shared" and policy == "latch_masked" and data_edge
    premature = stale and driver != "checked" and timing != "before_enable"
    valid = ((timing == "before_enable" and policy == "latch_masked")
             or (timing == "after_enable" and not premature))
    assert result["premature"] == premature
    assert result["valid_completion"] == valid
    assert result["no_valid_completion_in_trace"] == (timing != "never" and not valid)
    assert result["rejected_at"] == ([52] if stale and driver == "checked"
                                      and timing != "before_enable" else [])


def main():
    invoke, provenance = build_handlers()
    dimensions = [("shared", "separate"), ("latch_masked", "drop_masked"),
                  ("old", "checked", "no_gpio"),
                  ("never", "before_enable", "after_enable")]
    # Exhaust all middle-byte values of 0x00xx00, plus full-word controls.
    words = sorted(set([byte << 8 for byte in range(256)]
                       + [0xffffff, 0xaaaaaa, 0x555555]))
    rows, cases = [], 0
    for wiring, policy, driver, timing in itertools.product(*dimensions):
        counts = dict(premature=0, valid_completion=0, no_valid_completion_in_trace=0, rejected=0)
        for word in words:
            result = run_case(invoke, word, wiring, policy, driver, timing)
            check_closed_form(result, word, wiring, policy, driver, timing)
            for key in ("premature", "valid_completion", "no_valid_completion_in_trace"):
                counts[key] += result[key]
            counts["rejected"] += bool(result["rejected_at"])
            cases += 1
        rows.append(dict(wiring=wiring, policy=policy, driver=driver,
                         timing=timing, cases=len(words), **counts))
    witnesses = {}
    for wiring, driver in itertools.product(("shared", "separate"), ("old", "checked")):
        witnesses[wiring + "_" + driver] = run_case(
            invoke, 0x00a500, wiring, "latch_masked", driver, "after_enable", True)
    assert len({w["supplied_word"] for w in witnesses.values()}) == 1
    result = {
        "scope": "Actual isolated Linux handlers in a bounded behavioral environment; no full kernel, board, PIO or ASIC execution",
        "python": platform.python_version(),
        "compiler": subprocess.check_output(["cc", "--version"], text=True).splitlines()[0],
        "sources": provenance,
        "cases": cases, "payload_words": len(words),
        "checked_against_closed_form": cases,
        "model": {"initial_gpio_level": 0, "initial_irq_masked": True,
                  "initial_pending": False, "chip_select": "held active",
                  "cs_en": 0, "read_complete_slot": 49, "enable_slot": 52,
                  "ready_slots": [None, 50, 54], "handler_latency_slots": 0,
                  "post_handler_spi_reads": "not modeled",
                  "spi_command_and_clock_waveform": "assumed, not executed"},
        "groups": rows, "witnesses": witnesses,
    }
    output = ROOT / "results" / "shared_pin_irq.json"
    output.write_text(json.dumps(result, indent=2) + "\n")
    print("Checked %d cases using pinned Linux C handlers." % cases)
    for key, witness in witnesses.items():
        print("%s: word=%s accepted=%s rejected=%s" % (
            key, witness["supplied_word"], witness["accepted"], witness["rejected_at"]))
    print("Saved " + str(output.relative_to(ROOT)))


if __name__ == "__main__":
    main()
