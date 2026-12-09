#!/usr/bin/env python3
"""Compile and sweep the reported MLXBF gateway flag-packing regression.

This executes extracted Linux C expressions, not a controller, complete driver,
SMBus transaction, or physical emulator. The two-address illustration is an
explicitly hypothetical read-address router. Downloaded GPL-2.0 Linux source and
the generated C translation unit remain in build/, outside committed sources.
"""

import argparse
from collections import Counter
import ctypes
import hashlib
import html
import json
from pathlib import Path
import re
import subprocess
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build/mlxbf-address-sources"
REVISION = "d1f112e2fa9b7f60f5dfa51118a0dad57fd3df88"
SOURCE_URL = f"https://raw.githubusercontent.com/torvalds/linux/{REVISION}/drivers/i2c/busses/i2c-mlxbf.c"
PATCH_URL = "https://lists.openwall.net/linux-kernel/2026/09/03/2545"
BEFORE_SHA256 = "e6afc23e7a085dbb5e33020af736e19d29297ffaa4afdd1776690e6039f9f44f"
AFTER_SHA256 = "bbd1d626a59dbabb636fd4c180590f63b106718d48b74d1b7395c3143a4f95fc"
PATCH_SHA256 = "262132c945c8a21eb0581ce806efd264c6d2a9813a92d9788fd02e1822fd91a2"
BEFORE_BLOB = "24ccc4546ab881c0707aef9f4648f4387bc55dd4"
AFTER_BLOB = "93fc9f0ba72cfdcf154f2884938f02349a2c41b6"


def sha256(payload):
    return hashlib.sha256(payload).hexdigest()


def git_blob(payload):
    return hashlib.sha1(b"blob " + str(len(payload)).encode() + b"\0" + payload).hexdigest()


def checked_file(name, expected, url=None):
    path = BUILD / name
    if not path.exists():
        if url is None:
            raise RuntimeError("missing generated input: " + name)
        with urllib.request.urlopen(url, timeout=30) as response:
            payload = response.read()
        if sha256(payload) != expected:
            raise RuntimeError("download checksum mismatch: " + name)
        path.write_bytes(payload)
    payload = path.read_bytes()
    if sha256(payload) != expected:
        raise RuntimeError("cached checksum mismatch: " + name)
    return payload


def sources():
    BUILD.mkdir(parents=True, exist_ok=True)
    before = checked_file("i2c-mlxbf-before.c", BEFORE_SHA256, SOURCE_URL)
    patch_path = BUILD / "master-gw-flags.patch"
    if not patch_path.exists():
        with urllib.request.urlopen(PATCH_URL, timeout=30) as response:
            page = response.read()
        (BUILD / "patch-email.html").write_bytes(page)
        block = re.search(rb"<pre[^>]*>(.*?)</pre>", page, re.S).group(1).decode()
        message = html.unescape(re.sub(r"<[^>]+>", "", block))
        patch = message[message.index("diff --git "):].split("\n-- \n", 1)[0] + "\n"
        if sha256(patch.encode()) != PATCH_SHA256:
            raise RuntimeError("mailing-list patch checksum mismatch")
        patch_path.write_text(patch)
    patch = checked_file("master-gw-flags.patch", PATCH_SHA256).decode()
    # Apply the single published hunk with exact context, rather than silently
    # accepting a fuzzy patch or rebuilding the desired replacement ourselves.
    match = re.search(r"^@@ -(\d+),(\d+) \+(\d+),(\d+) @@[^\n]*\n(.*)\Z", patch, re.M | re.S)
    if match is None:
        raise RuntimeError("unexpected patch layout")
    start, old_count, new_start, new_count = map(int, match.group(1, 2, 3, 4))
    hunk = match.group(5).splitlines(keepends=True)
    if any(not line or line[0] not in " +-" for line in hunk):
        raise RuntimeError("unexpected patch hunk line")
    original = [line[1:] for line in hunk if line[0] in " -"]
    replacement = [line[1:] for line in hunk if line[0] in " +"]
    lines = before.decode().splitlines(keepends=True)
    if (start != new_start or len(original) != old_count or len(replacement) != new_count
            or lines[start - 1:start - 1 + old_count] != original):
        raise RuntimeError("patch does not match pinned base")
    after = "".join(lines[:start - 1] + replacement + lines[start - 1 + old_count:]).encode()
    if (sha256(after), git_blob(before), git_blob(after)) != (AFTER_SHA256, BEFORE_BLOB, AFTER_BLOB):
        raise RuntimeError("patched source or git-blob checksum mismatch")
    (BUILD / "i2c-mlxbf-after.c").write_bytes(after)
    return before.decode(), after.decode()


def one(pattern, source, name):
    matches = re.findall(pattern, source, re.M | re.S)
    if len(matches) != 1:
        raise RuntimeError("expected one " + name)
    return matches[0]


def compile_regression(before, after):
    defines = before[before.index("#define MLXBF_I2C_MASTER_LOCK_BIT"):
                     before.index("/* SMBus master GW Data descriptor. */")]
    flags = one(r"enum \{\n(\s*MLXBF_I2C_F_READ = .*?)\n\};", before, "flag enum")
    prefix_pattern = (r"static int mlxbf_i2c_smbus_enable\([^)]*\)\n\{\n"
                      r"(.*?)\n\t/\* Clear status bits\. \*/")
    body = one(prefix_pattern, before, "register construction")
    if body != one(prefix_pattern, after, "patched register construction"):
        raise RuntimeError("patch unexpectedly changes register packing")
    flag_pattern = r"(\t\tif \(op_idx == 0 && flags & MLXBF_I2C_F_SMBUS_OPERATION\) \{.*?\n\t\t\})"
    blocks = [one(flag_pattern, source, "flag extraction") for source in (before, after)]
    c_source = """// SPDX-License-Identifier: GPL-2.0
// Extracted Linux driver portions: Copyright (C) 2020 Mellanox Technologies, Ltd.
// Local wrappers isolate flag extraction and the gateway-word expressions.
#include <stdbool.h>
#include <stdint.h>
typedef uint8_t u8;
typedef uint32_t u32;
#define BIT(n) (1UL << (n))
static u32 rol32(u32 value, unsigned int shift) {
    return (value << (shift & 31)) | (value >> ((32 - shift) & 31));
}
""" + defines + "\nenum {\n" + flags + "\n};\n"
    c_source += "static u32 pack(u8 slave, u8 len, u8 block_en, u8 pec_en, bool read, bool stop) {\n"
    c_source += body + "\nreturn command;\n}\n"
    for version, block in zip(("before", "after"), blocks):
        c_source += f"u32 command_{version}(u8 slave, u8 len, u32 flags, u8 op_idx, bool read, bool stop) {{\n"
        c_source += "u8 block_en = 0, pec_en = 0;\n" + block
        c_source += "\nreturn pack(slave, len, block_en, pec_en, read, stop);\n}\n"
        c_source += f"u32 sequence_{version}(u8 slave, u8 len, u32 first_flags, u32 second_flags) {{\n"
        c_source += "u8 block_en = 0, pec_en = 0, op_idx; u32 flags;\n"
        c_source += "for (op_idx = 0; op_idx < 2; op_idx++) {\nflags = op_idx == 0 ? first_flags : second_flags;\n"
        c_source += block + "\n}\nreturn pack(slave, len, block_en, pec_en, true, true);\n}\n"
    path = BUILD / "regression.c"
    path.write_text(c_source)
    library = BUILD / "regression.dylib"
    command = ["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC", str(path), "-o", str(library)]
    subprocess.run(command, check=True, capture_output=True, text=True)
    lib = ctypes.CDLL(str(library))
    invoke, sequences = [], []
    for version in ("before", "after"):
        fn = getattr(lib, "command_" + version)
        fn.argtypes = [ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint32,
                       ctypes.c_uint8, ctypes.c_bool, ctypes.c_bool]
        fn.restype = ctypes.c_uint32
        invoke.append(fn)
        sequence = getattr(lib, "sequence_" + version)
        sequence.argtypes = [ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint32, ctypes.c_uint32]
        sequence.restype = ctypes.c_uint32
        sequences.append(sequence)
    return invoke, sequences, {"compiler": subprocess.run(["cc", "--version"], check=True, capture_output=True, text=True).stdout.splitlines()[0],
                    "command": command, "generated_c_sha256": sha256(path.read_bytes()),
                    "register_construction_sha256": sha256(body.encode()),
                    "flag_extraction_sha256": [sha256(block.encode()) for block in blocks]}


def reference(address, length, flags, op_idx, read, stop, patched):
    """Independent integer formula using the verified register bit positions."""
    active = op_idx == 0 and bool(flags & 0x10)
    block, pec = active and bool(flags & 0x20), active and bool(flags & 0x40)
    value = 0xE0000000 | (8 if stop else 0)
    value |= (1 << 19) if read else (1 << 28)
    value |= length << (4 if read else 21)
    value |= address << 12
    value |= int(block) << (11 if patched else 16)
    value |= int(pec) << (20 if patched else 26)
    return value


def measure(invoke, sequences):
    counts, examples = Counter(), {}
    # All addresses, including reserved ranges, are field-arithmetic controls.
    for address in range(128):
        for selector in range(8):
            flags = (selector & 7) << 4
            for op_idx in (0, 1):
                for read in (False, True):
                    for stop in (False, True):
                        words = [fn(address, 3, flags, op_idx, read, stop) for fn in invoke]
                        for patched, word in enumerate(words):
                            assert word == reference(address, 3, flags, op_idx, read, stop, patched)
                        counts["cases"] += 1
                        counts["register_words_differ"] += words[0] != words[1]
                        wrong = ((words[0] >> 12) & 127) != address
                        counts["address_field_corrupt"] += wrong
                        counts["read_phase_address_field_corrupt"] += wrong and read
                        assert ((words[1] >> 12) & 127) == address
                        active = op_idx == 0 and bool(flags & 0x10)
                        assert wrong == (active and bool(flags & 0x20) and not bool(address & 0x10))
                        if address == 0x20 and op_idx == 0 and read and stop:
                            examples[f"flags_0x{flags:02x}"] = {
                                "before_word": f"0x{words[0]:08x}", "after_word": f"0x{words[1]:08x}",
                                "before_address": (words[0] >> 12) & 127,
                                "after_address": (words[1] >> 12) & 127}
    length_cases = 0
    for length in range(128):
        for flags in (0x10, 0x30, 0x50, 0x70):
            for read in (False, True):
                for stop in (False, True):
                    for patched, fn in enumerate(invoke):
                        assert fn(0x20, length, flags, 0, read, stop) == reference(0x20, length, flags, 0, read, stop, patched)
                    length_cases += 1
    # A hypothetical address router, deliberately not a BlueField controller.
    addresses = [(fn(0x20, 1, 0x30, 0, True, True) >> 12) & 127 for fn in invoke]
    responders = {0x20: [0xA5, 0x3C], 0x30: [0xDE, 0xAD]}
    fixture = {
        "scope": "Hypothetical read-address routing only; not reported field silent corruption or full SMBus execution",
        "requested_address": 0x20, "flags": 0x30, "pec_requested": False,
        "decoded_before_address": addresses[0], "decoded_after_address": addresses[1],
        "only_intended_responder": {"before": "no address match", "after": responders[addresses[1]]},
        "two_responders": {"before": responders[addresses[0]], "after": responders[addresses[1]]},
        "assumptions": ["Controller emits the read-address field as decoded here.",
                        "The separately initialized second responder accepts the read and supplies its listed bytes.",
                        "Block-count handling, preceding command writes, ACK/PEC checking, bus timing, and controller status are not simulated."],
    }
    assert addresses == [0x30, 0x20]
    sequence_words = [fn(0x20, 1, 0x32, 0x01) for fn in sequences]
    for patched, word in enumerate(sequence_words):
        assert word == reference(0x20, 1, 0x32, 0, True, True, patched)
    assert [(word >> 12) & 127 for word in sequence_words] == [0x30, 0x20]
    return {"address_flag_sweep": dict(counts), "length_control_cases": length_cases,
            "independent_formula_matches": counts["cases"] + length_cases + 1,
            "two_operation_persistence_control": {
                "first_flags": "0x32: SMBUS_OPERATION | SMBUS_BLOCK | WRITE",
                "second_flags": "0x01: READ",
                "semantics": "Both extracted branches execute with the same block_en and pec_en locals; the second operation preserves the first operation's flags before constructing a read word.",
                "requested_address": 0x20, "length_field": 1,
                "before_word": f"0x{sequence_words[0]:08x}", "after_word": f"0x{sequence_words[1]:08x}",
                "before_address": 0x30, "after_address": 0x20,
                "scope": "Flag lifetime and subsequent register packing only, not the full transaction loop or MMIO"},
            "fixed_address_mismatches": 0, "examples_at_address_0x20_length_field_3": examples,
            "hypothetical_responder_fixture": fixture}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "results/mlxbf_address_regression.json")
    args = parser.parse_args()
    before, after = sources()
    invoke, sequences, compiled = compile_regression(before, after)
    result = {"scope": "Isolated authentic Linux flag-extraction and gateway-word C expressions, plus a hypothetical address router",
              "script_sha256": sha256(Path(__file__).read_bytes()),
              "source": {"commit": REVISION, "url": SOURCE_URL, "sha256": BEFORE_SHA256, "git_blob": BEFORE_BLOB, "license": "GPL-2.0"},
              "patch": {"url": PATCH_URL, "message_id": "20260903192001.114263-2-cbabroski@nvidia.com", "sha256": PATCH_SHA256,
                        "after_sha256": AFTER_SHA256, "after_git_blob": AFTER_BLOB,
                        "status": "Published patch applied locally to its exact base; no upstream-merge claim"},
              "compiled": compiled, "measurements": measure(invoke, sequences),
              "sweep_parameters": {"addresses": "0..127, including reserved values as arithmetic controls",
                                   "flags": "all eight combinations of SMBUS_OPERATION, SMBUS_BLOCK, and SMBUS_PEC",
                                   "operation_index": "0 or 1 with local block_en=pec_en=0; index1 is a guard control, not a multi-operation transaction",
                                   "direction": "read or write gateway-word construction",
                                   "stop": "false or true", "primary_length_field": 3,
                                   "length_controls": "all length-field values0..127 at address0x20; not all combinations are complete legal SMBus transactions"},
              "decision": "Useful conventional address-dispatch regression; no demonstrated need for receiver-population compression. This fixture initializes different responder addresses and payloads; the current frontier experiment starts every receiver identically and does not implement that setup.",
              "limitations": ["No full Linux driver, MMIO, controller, or pin-level execution.",
                              "Register fields are decoded using the driver constants, without independent hardware validation.",
                              "No field report of a second target hiding this fault is established.",
                              "A conventional two-address target model or an ordinary software register test can expose this arithmetic bug."]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"output": str(args.output), **result["measurements"]["address_flag_sweep"],
                      "length_control_cases": result["measurements"]["length_control_cases"]}))


if __name__ == "__main__":
    main()
