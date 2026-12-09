"""Compile the authentic Linux MCP23x17 debugfs access decision around its fix.

The changed driver declarations and the common regmap filtering functions are
extracted from hash-pinned upstream source. This does not execute a complete
debugfs read, bus transaction, interrupt handler, or Linux kernel. The caller
models register reads and device effects after consulting this access decision.

The real driver uses 16-bit values at stride-two register addresses. Thus a
debugfs read of 0x10 includes both INTCAPA/B bytes (0x10/0x11); direct predicate
tests of odd addresses below are controls, not actual debugfs transactions.
"""

import ctypes
import hashlib
import json
from pathlib import Path
import re
import subprocess
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "auto-regression-sources"
BEFORE = "b445f6237744df5e8d4f56f8733b2108c611220a"
AFTER = "b9b7fb29433b906635231d0a111224efa009198c"
SOURCES = {
    "before_driver": (
        BEFORE, "drivers/pinctrl/pinctrl-mcp23s08.c",
        "1b5b35140592a43abafd5e2fae164f81049b69ce0cfaf685b579a618354fdd6b",
        "mcp23x17-before-pinctrl-mcp23s08.c"),
    "after_driver": (
        AFTER, "drivers/pinctrl/pinctrl-mcp23s08.c",
        "2169d84cd90e4c9278962098188886a198b220aad6e74e9ae0cd970e2124c6e3",
        "mcp23x17-after-pinctrl-mcp23s08.c"),
    "regmap": (
        AFTER, "drivers/base/regmap/regmap.c",
        "6252e7a08cf68ab14601de37aeeb42d01008d13efd12bc6575a6c7647eeb777b",
        "mcp23x17-after-regmap.c"),
    "debugfs": (
        AFTER, "drivers/base/regmap/regmap-debugfs.c",
        "a579c532fc8f453f28b333d9495d5415e0d0463676eed80885a14821a5233251",
        "mcp23x17-after-regmap-debugfs.c"),
    "header": (
        AFTER, "include/linux/regmap.h",
        "2d9471d49798a7b524927f5d0cb878b76cba2b781a09ed7bfd1f783d5b199174",
        "mcp23x17-after-regmap.h"),
}

STUBS = r"""
#include <stdbool.h>
#include <stddef.h>
struct device;
struct regmap_range { unsigned int range_min, range_max; };
struct regmap_access_table {
    const struct regmap_range *yes_ranges;
    unsigned int n_yes_ranges;
    const struct regmap_range *no_ranges;
    unsigned int n_no_ranges;
};
/* Only fields read by the extracted filtering functions are represented. */
struct regmap {
    unsigned int max_register;
    int (*reg_read)(void *, unsigned int, unsigned int *);
    struct { void *format_write; } format;
    bool (*readable_reg)(struct device *, unsigned int);
    bool (*precious_reg)(struct device *, unsigned int);
    struct device *dev;
    const struct regmap_access_table *rd_table, *precious_table;
};
static int bus_read_present(void *context, unsigned int reg, unsigned int *val)
{
    (void)context; (void)reg; (void)val;
    return 0; /* Never called: the authentic predicate tests presence only. */
}
static bool regmap_cached(struct regmap *map, unsigned int reg)
{
    (void)map; (void)reg;
    return false; /* See the documented supported configuration below. */
}
"""


def _only(pattern, source, description):
    matches = re.findall(pattern, source, re.M | re.S)
    if len(matches) != 1:
        raise RuntimeError(f"Expected one {description}, found {len(matches)}")
    return matches[0]


def _function(source, name):
    return _only(
        r"^(?:static inline bool|static bool|bool) " + re.escape(name)
        + r"\([^)]*\)\n\{.*?^\}", source, name)


def _fetch(label, info):
    revision, source_path, expected_hash, filename = info
    url = f"https://raw.githubusercontent.com/torvalds/linux/{revision}/{source_path}"
    local_path = BUILD / filename
    if not local_path.exists():
        with urllib.request.urlopen(url, timeout=30) as response:
            payload = response.read()
        if hashlib.sha256(payload).hexdigest() != expected_hash:
            raise RuntimeError("Downloaded kernel source hash mismatch: " + label)
        local_path.write_bytes(payload)
    payload = local_path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != expected_hash:
        raise RuntimeError("Cached kernel source hash mismatch: " + label)
    return payload.decode(), {
        "commit": revision, "source_path": source_path,
        "url": url, "sha256": expected_hash, "bytes": len(payload),
    }


def build_accessors():
    """Return (ctypes printable(patched, reg), JSON-serializable provenance).

    `patched` selects the original (0) or fixed (nonzero) precious table.
    `reg` is a raw register address, not a logical register index. The result
    is 1 for printable and 0 for suppressed, before any device bus read.

    The modeled map has a working read bus, no write-only format, and no
    readability/precious callbacks or readability restrictions, matching the
    MCP23x17 configuration. regmap_cached() returns false: it is unreachable
    for readable addresses and there are no cache entries beyond max_register.
    This omits cache-only, corrupted-cache, alternate-callback, and alternate
    format modes. The wrapper supplies minimal C types; it is not kernel ABI
    compatible. All extracted function bodies are otherwise unchanged.
    """
    BUILD.mkdir(parents=True, exist_ok=True)
    sources, source_provenance = {}, {}
    for label, info in SOURCES.items():
        sources[label], source_provenance[label] = _fetch(label, info)

    driver = sources["after_driver"]
    constants = []
    for name in ("MCP_INTCAP", "MCP_GPIO", "MCP_OLAT"):
        constants.append(_only(r"^#define " + name + r"[^\n]*", driver, name))

    declarations = []
    for label in ("before", "after"):
        source = sources[label + "_driver"]
        for kind, name in (("regmap_range", "mcp23x17_precious_range"),
                           ("regmap_access_table", "mcp23x17_precious_table")):
            declaration = _only(
                r"^static const struct " + kind + " " + name
                + r" = \{.*?^\};", source, name)
            # Renaming keeps both otherwise-identical declarations in one TU.
            declarations.append(declaration.replace(
                "mcp23x17_precious_", "mcp23x17_" + label + "_precious_"))

    config = _only(r"^const struct regmap_config mcp23x17_regmap = \{.*?^\};",
                   driver, "MCP23x17 register-map configuration")
    max_register = _only(r"\.max_register = ([^,\n]+)", config, "max_register")
    stride = int(_only(r"\.reg_stride = (\d+)", config, "reg_stride"))
    val_bits = int(_only(r"\.val_bits = (\d+)", config, "val_bits"))
    if (stride, val_bits, max_register) != (2, 16, "MCP_OLAT << 1"):
        raise RuntimeError("Unexpected source register-map configuration")

    function_names = ["regmap_reg_in_ranges", "regmap_check_range_table",
                      "regmap_readable", "regmap_precious"]
    functions = [_function(sources["header"], "regmap_reg_in_range")]
    functions += [_function(sources["regmap"], name) for name in function_names]
    functions += [_function(sources["debugfs"], "regmap_printable")]
    wrapper = r"""
int printable(int patched, unsigned int reg)
{
    struct regmap map = {
        .max_register = MAX_REGISTER,
        .reg_read = bus_read_present,
        .precious_table = patched ? &mcp23x17_after_precious_table
                                  : &mcp23x17_before_precious_table,
    };
    return regmap_printable(&map, reg);
}
""".replace("MAX_REGISTER", max_register)
    generated = ("// SPDX-License-Identifier: GPL-2.0\n"
                 "// Extracted Linux code with standalone test stubs.\n"
                 + STUBS + "\n".join(constants + declarations + functions)
                 + wrapper)
    c_path = BUILD / "mcp23x17-accessors.c"
    c_path.write_text(generated)
    library = BUILD / "mcp23x17-accessors.so"
    # Suppress two warnings in the unmodified kernel range-table functions.
    command = ["cc", "-std=c99", "-Wall", "-Wextra", "-Werror",
               "-Wno-unused-parameter", "-Wno-sign-compare", "-fPIC", "-shared",
               str(c_path), "-o", str(library)]
    subprocess.run(command, check=True)
    dll = ctypes.CDLL(str(library))
    printable = dll.printable
    printable.argtypes = [ctypes.c_int, ctypes.c_uint]
    printable.restype = ctypes.c_int

    controls = []
    for reg in range(0x16):
        before, after = printable(0, reg), printable(1, reg)
        expected_before = int(reg <= 0x14 and reg != 0x12)
        expected_after = int(reg <= 0x14 and not 0x10 <= reg <= 0x12)
        if (before, after) != (expected_before, expected_after):
            raise AssertionError(f"Unexpected access predicate at {reg:#x}")
        controls.append({"register": reg, "before": before, "after": after,
                         "debugfs_stride_address": reg % stride == 0})

    provenance = {
        "fix_commit": AFTER, "parent_commit": BEFORE,
        "fix_url": f"https://github.com/torvalds/linux/commit/{AFTER}",
        "sources": source_provenance,
        "extracted_functions": ["regmap_reg_in_range"] + function_names
                               + ["regmap_printable"],
        "register_stride": stride, "value_bits": val_bits,
        "max_register": 0x14,
        "generated_c_sha256": hashlib.sha256(generated.encode()).hexdigest(),
        "compiler": subprocess.check_output(["cc", "--version"], text=True)
                              .splitlines()[0],
        "control_registers": controls,
        "limits": [
            "Executes access predicates and changed declarations, not a debugfs read or Linux kernel.",
            "Minimal type layouts; bus-read presence stub is never invoked.",
            "No alternate callbacks, write-only format, or out-of-range cached values.",
            "No register-read side effects are implemented here; caller models device state.",
            "Odd-address predicate controls are not stride-two debugfs transactions.",
        ],
    }
    return printable, provenance


if __name__ == "__main__":
    _, provenance = build_accessors()
    print(json.dumps(provenance, indent=2))
