# SPDX-License-Identifier: Apache-2.0
"""Compare independently predicted execution traces to the four-engine RTL."""

from collections import Counter
from hashlib import sha256
from pathlib import Path
from random import Random
import argparse
import json
import subprocess
from tempfile import TemporaryDirectory

from model import Engine, modbus_crc

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCES = [
    "src/flex_core.v",
    "src/flex_loader.v",
    "src/shared_sram.v",
    "src/flex_top_6.v",
    "test/models/ihp/RM_IHPSG13_1P_core_behavioral_bm_bist.v",
    "test/models/ihp/RM_IHPSG13_1P_512x16_c2_bm_bist.v",
    "experiments/hx711_timing/loader_tasks.vh",
    "test/build7_reference/run.py",
    "test/build7_reference/model.py",
    "test/build7_reference/trace.sv",
]
FIELDS = [
    ("pc", 10),
    ("pins", 4),
    ("oe", 4),
    ("tx", 8),
    ("rx", 8),
    ("acc", 8),
    ("word", 16),
    ("count", 8),
    ("delay", 12),
    ("watchdog", 20),
    ("running", 1),
    ("paused", 1),
    ("done", 1),
    ("fault", 1),
    ("armed", 1),
    ("pending", 1),
]
INVALID = [
    0x0001,
    0x1010,
    0x3200,
    0x4101,
    0x4200,
    0x4301,
    0x4501,
    0x4601,
    0x4901,
    0x4A01,
    0x4B06,
    0x4BFF,
    0x5010,
    0x6000,
    0x6100,
    0x7200,
    0x8008,
    0x8120,
    0x9008,
    0xA100,
    0xB010,
    0xD001,
    0xF010,
]


def program(rng, index, address):
    """Mix random straight-line code, short branch diamonds and finite loops."""
    # Start on a common level. Every engine writes a different nonzero pair
    # to the same address, then reads back in slot order.
    base = rng.choice([2, 60, 247, 256, 375])
    code = [
        0x4401 + index % 4,
        0x4A00,
        0x4400 + rng.randrange(1, 256),
        0x4E00 + address,
        0x4C00 + address,
        0x4B01,
        0x4B04,
        0x4B05,
        0x4B03,
        0x4900,
        0xB003,
        0x8104,
        0x9001,
    ]
    for _ in range(rng.randrange(26, 43)):
        where = base + len(code)
        after = where + 2
        shared = rng.choice([0, 255, 256, 511, address, rng.randrange(512)])
        byte = rng.randrange(256)
        nibble = rng.randrange(16)
        block = rng.choice(
            [
                [0x1000 + nibble],
                [0x2000 + rng.randrange(8)],
                [0x3000 + after, 0x0001],
                [0x4000 + byte],
                [rng.choice([0x4100, 0x4300, 0x4500, 0x4600, 0x4900, 0x4A00])],
                [0x4400 + byte],
                [0x4700 + byte],
                [0x4800 + byte],
                [0x4B00 + rng.randrange(6)],
                [0x4C00 + shared],
                [0x4E00 + shared],
                [0x5000 + nibble],
                [0x6000 + rng.randint(1, 4), 0x9000 + byte % 8, 0x7000 + where + 1],
                [0x8000 + byte % 8],
                [0x8100 + byte % 32],
                [0x9000 + byte % 8],
                [0xA000 + byte, 0x4400 + byte],
                [0xB000 + nibble],
                [0xC000 + (after // 64) * 512 + (byte % 8) * 64 + after % 64, 0x1000 + nibble],
                [0xE000 + rng.choice([0, 4, 4095])],
                [0xF000 + nibble],
            ]
        )
        code.extend(block)
    # Spread every failure mode over the four engines.
    ending = (index // 4 + index % 4) % 8
    endings = {
        0: [0],
        1: [0xE000, 0xD000],
        2: [0x31FE],
        3: [0x31FF],
        4: [0xE001, 0x2FFF],
        5: [0xE001, 0xD000],
        6: [INVALID[(index // 32 * 4 + index % 4) % len(INVALID)]],
        7: [0x7000],
    }
    code.extend(endings[ending])
    if base + len(code) > 510:
        raise ValueError("generated image overlaps terminal probe")
    image = {0: 0x8007, 1: 0x3000 + base}
    image.update(enumerate(code, start=base))
    if ending == 3:
        image[511] = 0x100F
    return image


def pack(engine):
    result = 0
    for name, width in FIELDS:
        value = getattr(engine, name)
        if name == "pending":
            value = value is not None
        elif name == "pc" and engine.fault:
            value = 0
        if not 0 <= value < (1 << width):
            raise ValueError(f"out of range {name}={value}")
        result = result << width | value
    return result


def generate(seed, trials):
    rng = Random(seed)
    vectors = [trials]
    rows = []
    counts = Counter()
    for trial in range(trials):
        memory = [0] * 512
        shared = rng.choice([0, 255, 256, 511, rng.randrange(512)])
        engines = [Engine(program(rng, 4 * trial + n, shared)) for n in range(4)]
        phase = trial % 4
        taps = [rng.randrange(8) for _ in engines]
        # Routes 0 and 1 drive a disjoint pair. Inputs 2 and 3 are observers.
        uploads = []
        for n, engine in enumerate(engines):
            route = 0x7000 + (taps[n] << 8) + ((9 + 2 * n) << 4) + 8 + 2 * n
            uploads.extend([route, len(engine.image)])
            for addr, word in engine.image.items():
                uploads.extend([addr, word])

        inputs = []
        settled = 0
        for cycle in range(600):
            inputs.append(rng.randrange(256) | (128 if cycle < 3 else 0))
            pads = inputs[cycle - 2] if cycle >= 2 else 0
            pins = enables = 0
            owner = (phase + cycle) % 4
            for n, engine in enumerate(engines):
                local = (
                    ((pads >> (2 * n)) & 3) | (((pads >> taps[n]) & 1) << 2) | ((pads >> 7) << 3)
                )
                engine.step(local, n == owner, memory, counts)
                pins |= (engine.pins & 3) << (2 * n)
                enables |= (engine.oe & 3) << (2 * n)
            next_slot = 1 << ((owner + 1) % 4)
            rows.append((trial, cycle, (next_slot, pins, enables, *map(pack, engines))))
            if all(not e.running or (e.paused and not e.watchdog) for e in engines):
                settled += 1
                if settled == 5:
                    break
        else:
            raise RuntimeError(f"unterminated trial {trial}")
        counts["paused"] += sum(e.paused for e in engines)
        vectors.extend([phase, len(inputs), *uploads, *inputs])
    return "".join(f"{x:x}\n" for x in vectors), rows, counts


def simulate(folder, vectors, mutation=None):
    (folder / "vectors.hex").write_text(vectors)
    files = [ROOT / s for s in SOURCES if s.endswith(".v")]
    if mutation:
        source, old, new = mutation
        original = ROOT / source
        text = original.read_text()
        if text.count(old) != 1:
            raise RuntimeError(f"control site changed in {source}")
        edited = folder / original.name
        edited.write_text(text.replace(old, new))
        files[files.index(original)] = edited
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-DSIM",
            "-DFUNCTIONAL",
            "-I",
            ROOT / "experiments/hx711_timing",
            "-s",
            "reference_trace",
            "-o",
            "trace.vvp",
            *files,
            HERE / "trace.sv",
        ],
        cwd=folder,
        check=True,
    )
    sim = subprocess.run(["vvp", "trace.vvp"], cwd=folder, text=True, stdout=subprocess.PIPE)
    if sim.returncode:
        raise RuntimeError(f"RTL simulation failed\n{sim.stdout[-500:]}")
    output = sim.stdout
    return [line.split()[1:] for line in output.splitlines() if line.startswith("T ")]


def mismatch(rows, traces):
    if len(traces) != len(rows):
        raise RuntimeError(f"expected {len(rows)} trace rows, got {len(traces)}")
    for (trial, cycle, expected), values in zip(rows, traces):
        if len(values) != len(expected):
            raise RuntimeError("incomplete trace")
        for lane, (want, raw) in enumerate(zip(expected, values)):
            got = int(raw, 16)  # X and Z also fail the run.
            if got == want:
                continue
            if lane < 3:
                field = ("slot", "pins", "oe")[lane]
            else:
                for name, width in reversed(FIELDS):
                    mask = (1 << width) - 1
                    if (want & mask) != (got & mask):
                        field = f"engine {lane - 3} {name}"
                        want, got = want & mask, got & mask
                        break
                    want >>= width
                    got >>= width
            return f"trial {trial}, edge {cycle}, {field}: {want:#x} expected, {got:#x} observed"
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=712506)
    parser.add_argument("--trials", type=int, default=64)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("--trials must be positive")
    crc = 65535
    for byte in b"123456789":
        crc = modbus_crc(crc, byte)
    if crc != 0x4B37:
        raise RuntimeError("CRC-16/MODBUS check vector failed")

    vectors, rows, counts = generate(args.seed, args.trials)
    if args.trials >= 64:
        required = [f"op_{i:X}" for i in range(16)] + [f"word_{i}" for i in range(6)]
        required += [
            "pin_taken",
            "pin_fallthrough",
            "edge_shifts",
            "loads",
            "stores",
            "memory_wait_edges",
            "halt",
            "paused",
            "hole",
            "overflow",
            "timeout",
            "invalid",
        ]
        for event in required:
            if not counts[event]:
                raise RuntimeError(f"missing coverage for {event}")
    report = dict(
        seed=args.seed,
        groups=args.trials,
        programs=4 * args.trials,
        edges=len(rows),
        engine_edge_comparisons=4 * len(rows),
        events=dict(counts),
        stimulus_sha256=sha256(vectors.encode()).hexdigest(),
        sources={p: sha256((ROOT / p).read_bytes()).hexdigest() for p in SOURCES},
    )
    with TemporaryDirectory() as folder:
        error = mismatch(rows, simulate(Path(folder), vectors))
        if error:
            raise RuntimeError(error)
        controls = {
            "word addition": (
                "src/flex_core.v",
                "word_acc + {accumulator",
                "word_acc ^ {accumulator",
            ),
            "CRC polynomial": ("src/flex_core.v", "16'ha001", "16'ha003"),
            "slot order": ("src/shared_sram.v", "owner = cursor[1:0]", "owner = ~cursor[1:0]"),
        }
        checks = {}
        short, expected, _ = generate(712506, 1)
        for name, mutation in controls.items():
            failure = mismatch(expected, simulate(Path(folder), short, mutation))
            if not failure or ("slot:" if name == "slot order" else " word:") not in failure:
                raise RuntimeError(f"{name} escaped or failed unexpectedly: {failure}")
            checks[name] = failure
    report["detected_mutations"] = checks
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
