# SPDX-License-Identifier: Apache-2.0
"""Prove the four-engine transition compositionally, or check its saved receipts."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import argparse
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ISA = HERE.parent / "build7_isa_proof"
RESULT = ROOT / "results/build7/whole"
SOURCES = [
    *[
        (ROOT / "src" / name)
        for name in (
            "flex_core.v",
            "flex_loader.v",
            "flex_top_6.v",
            "imem.vh",
            "shared_sram.v",
        )
    ],
    *[
        ISA / name
        for name in (
            "step.sv",
            "contract.vh",
            "loader_contract.vh",
            "prove.py",
            "campaign.py",
            "survivors.py",
        )
    ],
    *[HERE / name for name in ("memory.vh", "blocks.py", "chip.py", "run.py")],
]


def require(condition, label):
    if not condition:
        raise ValueError(label)


def fingerprint():
    return {
        str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in SOURCES
    }


def verify(records):
    core, top, blocks = [records[k] for k in ("core", "top", "blocks")]
    require(records["files"] == fingerprint(), "input identity")
    manifest = ROOT / "experiments/build7/qualification-inputs.sha256"
    lines = manifest.read_text().splitlines()
    require(len(lines) == 18, "frozen inputs")
    for row in lines:
        digest, path = row.split()
        require(sha256((ROOT / path).read_bytes()).hexdigest() == digest, path)
    require(
        all(records["files"][p] == v for p, v in core["sources"].items()),
        "core binding",
    )
    require(
        top["source_sha256"]
        == {
            Path(p).name: v for p, v in records["files"].items() if p.startswith("src/")
        },
        "fabric binding",
    )
    require(
        core["opcode_groups"]
        == {
            k: dict(decode_witness="SAT", difference="UNSAT")
            for k in "0123456789abcdef"
        },
        "opcode coverage",
    )
    require(
        top["mismatch"] == "UNSAT"
        and top["state_bits"] == 142
        and top["observed_bits"] == 713
        and top["symbolic_bits"] == 757,
        "fabric",
    )
    require(len(set(top["witnesses"])) == 10, "top witness count")
    routes = ["ba98", "fedc", "3210", "7654"]
    require(
        blocks["loaders"] == {route: "UNSAT" for route in routes},
        "route-specific loaders",
    )
    expected = {"top": 142, "top/shared_memory": 10, "top/shared_memory/dmem": "SRAM"}
    for i, route in enumerate(routes):
        stem = f"engines[{i}]."
        for name, size, params in (
            ("core", 624, dict(PROGRAM_ADDRESS_BITS=9, SHARED_DATA=1)),
            (
                "loader",
                99,
                dict(PROGRAM_ADDRESS_BITS=9, DEFAULT_ROUTE=int(route, 16), QUAD=1),
            ),
        ):
            expected["top/" + stem + name] = size
            require(
                top["instance_parameters"][stem + name]
                == dict(module="flex_" + name, parameters=params),
                "unproved instance profile",
            )
        expected["top/" + stem + "core/sram_store.imem"] = "SRAM"
    require(
        blocks["hierarchy"] == expected and len(top["instance_parameters"]) == 9,
        "hierarchy",
    )
    require(
        top["instance_parameters"]["shared_memory"]
        == dict(module="shared_sram", parameters={}),
        "arbiter instance",
    )
    require(
        blocks["arbitration"]
        == dict(
            difference="UNSAT",
            witnesses=[0, 32]
            + [base + slot for base in (0, 16, 32) for slot in (1, 2, 4, 8)],
        ),
        "memory commands",
    )
    groups = [
        [x["difference"] for x in core["negative_controls"].values()],
        list(blocks["mutations"].values()),
        [x["mismatch"] for x in top["mutations"].values()],
    ]
    require(
        [len(g) for g in groups] == [8, 8, 16]
        and all(set(g) == {"SAT"} for g in groups),
        "planted faults",
    )
    print("22 mismatch queries UNSAT, 40 witnesses SAT, 32 seeded errors detected")
    print("3,044 digital state bits. Five unconstrained 16-bit SRAM outputs.")


def generate(out):
    before = fingerprint()
    out.mkdir(parents=True, exist_ok=False)

    def prove(item):
        key, script, result = item
        with (out / (key + ".log")).open("w") as log:
            subprocess.run(
                [sys.executable, "-B", script, "--out", out / key],
                cwd=ROOT,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
            )
        return key, json.loads((out / key / result).read_text())

    jobs = [
        ("core", ISA / "prove.py", "proof.json"),
        ("blocks", HERE / "blocks.py", "result.json"),
        ("top", HERE / "chip.py", "result.json"),
    ]
    with ThreadPoolExecutor(3) as pool:
        records = dict(pool.map(prove, jobs))
    records["files"] = before
    records["yosys"] = subprocess.check_output(["yosys", "-V"], text=True).strip()
    verify(records)
    (out / "proof.json").write_text(
        json.dumps(records, sort_keys=True, indent=2) + "\n"
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, help="solve afresh in a new work directory")
    cli.add_argument("--receipt", type=Path, default=RESULT / "proof.json")
    args = cli.parse_args()
    if args.out:
        generate(args.out.resolve())
    else:
        print("Checking saved receipts only. Use --out to run Yosys.")
        verify(json.loads(args.receipt.read_text()))
