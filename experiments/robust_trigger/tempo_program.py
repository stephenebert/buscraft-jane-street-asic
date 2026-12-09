#!/usr/bin/env python3
"""Fair two-engine Tempo firmware for the frozen robust-trigger experiment.

Uses the unchanged, hash-pinned upstream assembler and public documented ISA.
Engine 0 monitors SDA transitions with SCL high and reports START/STOP through
the two shared sticky events. Engine 1 parses the requested write pointer and
repeated-start read, recovers on later STARTs, and emits the selected GPIO edge.

This is bounded single-controller digital-bus firmware, not a general I2C
analyzer or evidence that one architecture is superior. See plan.json.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

REVISION = "65e0a742c1f91ac730c137afea5e154287267d67"
ASSEMBLER_SHA256 = "891669d61c6743cfeca2c1154cecccf9a19e3f9a961a522c6a95b317a77c4242"
REPO = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = REPO / "build/competitor-feasibility-01/tempo"


MONITOR_SOURCE = """# Engine 0: sticky START (event0) / STOP (event1) observer.
# Synchronized pin0=SDA and pin1=SCL. Never enable a protocol output.
WAIT high0
high_sda:
WAIT low0
IN right1, 1
ALU and, 128
JMP zero, low_sda
EVENT set0
low_sda:
WAIT high0
IN right1, 1
ALU and, 128
JMP zero, high_sda
EVENT set1
JMP always, high_sda
"""


def _assembler(source_root: Path):
    path = source_root / "protocol_emulator/software/assembler.py"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != ASSEMBLER_SHA256:
        raise ValueError(f"Tempo assembler source hash mismatch: {path}")
    name = "robust_trigger_pinned_tempo_assembler"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ValueError("Cannot load the pinned Tempo assembler")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def firmware(recipe: dict, source_root: Path | str | None = None) -> dict:
    """Return engine words, source assembly, and public host configuration.

    Registers in each engine's ``register_writes`` are page-relative byte
    addresses. Host must stop both engines, load both instruction memories and
    configuration, then issue the one global 0x7e write returned under ``arm``.
    No subsequent host request is needed. Successful detection holds the output
    high, as required by the recipe; each independent case is initially armed.
    """
    address, pointer = int(recipe["address"]), int(recipe["pointer"])
    byte, fall = int(recipe["data_byte"]), int(recipe["fall_in_byte"])
    pin, level = int(recipe["output_pin"]), int(recipe["output_level"])
    if not 0 <= address < 128 or not 0 <= pointer < 256:
        raise ValueError("Recipe address/pointer out of range")
    if byte < 0 or not 1 <= fall <= 8 or byte * 9 + fall > 256:
        raise ValueError("Recipe edge exceeds the counter or data-bit range")
    if pin not in range(2, 8) or level != 1:
        raise ValueError("This benchmark requires a rising output distinct from SDA/SCL")
    mask = 1 << pin
    # Y is the header phase: 0 write address, 1 pointer, 2 read address.
    # The comparison dispatch decrements Y but each successful comparison sets
    # the following phase explicitly. Y=3 means all headers have qualified.
    # A blocking WAIT may end only at the next bus edge after STOP; event checks
    # before sampling that next data bit recognize the new START and recover.
    parser_source = f"""# Engine 1: recoverable transaction qualification and GPIO stimulus.
SET pins, 0
SET dirs, {mask}
SET y, 0
idle:
EVENT wait0
start_event:
EVENT clear0
JMP event1, reset_phase
ALU from_y
ALU xor, 2
JMP zero, after_start
reset_phase:
SET y, 0
after_start:
EVENT clear1
nextbyte:
SET x, 7
SET sr, 0
bits:
WAIT low1
JMP event0, start_event
JMP event1, abort
WAIT high1
IN left0
JMP xnz, bits
JMP yzero, write_cmp
JMP ynz, cmp_tail
cmp_tail:
JMP yzero, pointer_cmp
read_cmp:
ALU xor, {address * 2 + 1}
JMP nonzero, abort
SET y, 3
JMP always, ack
pointer_cmp:
ALU xor, {pointer}
JMP nonzero, abort
SET y, 2
JMP always, ack
write_cmp:
ALU xor, {address * 2}
JMP nonzero, abort
SET y, 1
ack:
WAIT low1
JMP event0, start_event
JMP event1, abort
WAIT high1
SET sr, 0
IN left0
JMP nonzero, abort
ALU from_y
ALU xor, 1
JMP zero, nextbyte
ALU xor, 3
JMP zero, idle
WAIT low1
SET x, {byte * 9 + fall - 1}
data:
WAIT high1
WAIT low1
JMP event0, start_event
JMP event1, abort
JMP xnz, data
SET pins, {mask}
park:
JMP always, park
abort:
SET y, 0
EVENT clear1
JMP always, idle
"""
    assembler = _assembler(Path(source_root) if source_root else DEFAULT_SOURCE)
    engines = []
    for engine, (source, ownership) in enumerate(((MONITOR_SOURCE, 0), (parser_source, mask))):
        program = assembler.assemble(source)
        engines.append({
            "engine": engine,
            "words": program.words,
            "word_count": len(program.words),
            "bits_per_word": 24,
            "instruction_bits": 24 * len(program.words),
            "source": source,
            "labels": program.labels,
            "ownership_mask": ownership,
            "open_drain_mask": 0,
            "divider": 0,
            "timeout": 0,
            "register_writes": [[8, ownership], [9, 0], [10, 0], [11, 0], [12, 0], [13, 0]],
        })
    return {
        "schema": "robust-trigger-tempo-firmware-v1",
        "upstream_revision": REVISION,
        "assembler_sha256": ASSEMBLER_SHA256,
        "clock_hz": 50_000_000,
        "recipe": recipe,
        "engines": engines,
        "total_words": sum(e["word_count"] for e in engines),
        "total_instruction_bits": sum(e["instruction_bits"] for e in engines),
        "arm": {"address": 0x7E, "value": 0xF3},
        "scope": "One rising event after a qualifying transaction, armed once per case; digital single-controller initially idle bus with declared setup/hold intervals.",
    }


build = firmware


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recipe", default="mcp", choices=["mcp", "changed"])
    parser.add_argument("--source-root", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plan = json.loads((Path(__file__).with_name("plan.json")).read_text())
    recipe = next(r for r in plan["recipes"] if r["id"] == args.recipe)
    result = firmware(recipe, args.source_root)
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "firmware.json").write_text(json.dumps(result, indent=2) + "\n")
    for engine in result["engines"]:
        stem = args.output / f"engine-{engine['engine']}"
        stem.with_suffix(".asm").write_text(engine["source"])
        stem.with_suffix(".hex").write_text("".join(f"{word:06x}\n" for word in engine["words"]))


if __name__ == "__main__":
    main()
