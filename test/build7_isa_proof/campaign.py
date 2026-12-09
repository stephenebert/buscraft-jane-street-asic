# SPDX-License-Identifier: Apache-2.0
"""Systematic one-site RTL mutations against existing four-engine fixtures."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "test/build7_reference"))
import run as reference  # noqa: E402

FROZEN = {
    "core": "789efacbf44d2e3ff11582a095cfdcbc270b65ddf800b597f26326e74430a278",
    "loader": "4db95f75833c462c280409747d881110bb2a7518555b1e417c86e4116a1bd96e",
}
SUITES = [
    (
        "public",
        "quad_public_tb",
        "experiments/build7/public_tb.sv",
        "PASS Build 7 public ports",
    ),
    ("execution", "reference_trace", "test/build7_reference/trace.sv", None),
    (
        "boundaries",
        "boundaries_tb",
        "experiments/build7/boundaries_tb.sv",
        "PASS selector,",
    ),
    (
        "readback",
        "readback_tb",
        "experiments/build7/readback_tb.sv",
        "PASS 96 readback cases",
    ),
]
SEED = 712506
GROUPS = 4


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def sites():
    """One change per condition or assignment in the frozen procedural code."""
    for unit, expected in FROZEN.items():
        path = ROOT / f"src/flex_{unit}.v"
        if digest(path) != expected:
            raise ValueError(f"{unit} source changed")
        src = path.read_text()
        # Erase comments while preserving line numbers and character offsets.
        flat = re.sub(r"//[^\n]*", lambda m: " " * len(m[0]), src)
        changes = []
        for match in re.finditer(r"\bif\s*\(", flat):
            begin = end = match.end()
            depth = 1
            while depth:
                depth += (flat[end] == "(") - (flat[end] == ")")
                end += 1
            expr = src[begin : end - 1]
            if expr in ("PROGRAM_ADDRESS_BITS == 9", "!SHARED_DATA"):
                continue
            if (
                "program_memory[" in flat[end : end + 88]
                and "legacy_store" in flat[begin - 220 : begin]
            ):
                continue
            changes.append((begin, end - 1, "invert guard", "!(" + expr + ")"))
        # Nonblocking state assignments, including task bodies. The loader
        # additionally has a blocking decoder and explicit hold defaults.
        for m in re.finditer(r"(?<![!>=])(?:<=|(?<!<)=(?!=))\s*([^;]+);", flat):
            begin, end = m.span(1)
            prefix = flat[:begin].rsplit("\n", 1)[-1]
            if "<=" not in prefix and unit != "loader":
                continue
            if unit == "loader" and begin < flat.index("always @*"):
                continue
            if "program_memory[" in prefix:
                continue
            rhs = src[begin:end]
            changes.append(
                (begin, end, "flip assignment bit 0", "(" + rhs + ") ^ 1'b1")
            )
        for index, (a, b, rule, replacement) in enumerate(sorted(changes), 1):
            changed = src[:a] + replacement + src[b:]
            where = dict(
                id=f"{unit}-{index:03}",
                line=src.count("\n", 0, a) + 1,
                column=a - src.rfind("\n", 0, a),
                rule=rule,
                expression=" ".join(src[a:b].split()),
                sha256=sha256(changed.encode()).hexdigest(),
            )
            yield where, path, changed


def exercise(folder, mutant, vectors, expected):
    files = [ROOT / x for x in reference.SOURCES if x.endswith(".v")]
    if mutant:
        meta, original, contents = mutant
        local = folder / original.name
        local.write_text(contents)
        files[files.index(original)] = local
    (folder / "vectors.hex").write_text(vectors)
    for name, top, fixture, marker in SUITES:
        command = [
            "iverilog",
            "-g2012",
            "-DFUNCTIONAL",
            "-DSIM",
            "-I",
            ROOT / "experiments/hx711_timing",
            "-s",
            top,
            "-o",
            "test.vvp",
            *files,
            ROOT / fixture,
        ]
        subprocess.run(command, cwd=folder, check=True, capture_output=True, text=True)
        args = ["vvp", "test.vvp"] + (["+quick"] if name == "public" else [])
        sim = subprocess.run(
            args, cwd=folder, capture_output=True, text=True, timeout=90
        )
        if sim.returncode:
            # A simulator crash or compiler error is not a detection.
            fail = re.search(
                r"^FATAL: [^\n]*?\.s?vh?:\d+:\s*([^\n]+)", sim.stdout, re.M
            )
            if not fail:
                raise RuntimeError(f"{name}: {sim.stderr} {sim.stdout[-400:]}")
            return name, "fixture assertion: " + fail[1].strip()
        if marker and marker not in sim.stdout:
            raise RuntimeError("no completion marker for " + name)
        if name == "execution":
            traces = [
                s.split()[1:] for s in sim.stdout.splitlines() if s.startswith("T ")
            ]
            try:
                failure = reference.mismatch(expected, traces)
            except ValueError as exc:
                if "invalid literal for int()" not in str(exc):
                    raise
                failure = "unknown state on a sampled execution edge"
            if failure:
                return name, failure
    return None, None


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--jobs", type=int, default=2)
    args = cli.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    mutants = list(sites())
    ids = [m[0]["sha256"] for m in mutants]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate source mutation")
    vectors, expected, _ = reference.generate(SEED, GROUPS)

    def trial(m):
        meta = m[0] if m else dict(id="baseline")
        with TemporaryDirectory(dir=out) as temp:
            killed, why = exercise(Path(temp), m, vectors, expected)
        record = dict(meta, detected_by=killed, symptom=why)
        (out / (meta["id"] + ".json")).write_text(json.dumps(record, indent=2) + "\n")
        return record

    print(len(mutants), "mutants selected", flush=True)
    if trial(None)["detected_by"]:
        raise RuntimeError("baseline failed")
    with ThreadPoolExecutor(args.jobs) as pool:
        records = list(pool.map(trial, mutants))
    sources = {x: digest(ROOT / x) for x in reference.SOURCES + [s[2] for s in SUITES]}
    sources[str(Path(__file__).relative_to(ROOT))] = digest(Path(__file__))
    scores = dict(Counter(r["detected_by"] or "survived" for r in records))
    report = dict(
        sources=sources,
        seed=SEED,
        groups=GROUPS,
        edges=len(expected),
        vectors_sha256=sha256(vectors.encode()).hexdigest(),
        counts=scores,
        mutations=records,
    )
    (out / "campaign.json").write_text(json.dumps(report, indent=2) + "\n")
    print(scores)


if __name__ == "__main__":
    main()
