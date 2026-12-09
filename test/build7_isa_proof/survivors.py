# SPDX-License-Identifier: Apache-2.0
"""Check the loader contract and distinguish surviving simulated mutations."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
from campaign import HERE, ROOT, FROZEN, sites, digest
from prove import unique, miter

PROFILES = ["ba98", "fedc", "3210", "7654"]


def classify(folder, unit, source, route="ba98"):
    folder.mkdir()
    if unit == "loader":
        design = unique(
            source, "    input wire clk,", "    output wire bad,\n    input wire clk,"
        )
        design = unique(
            design,
            "endmodule",
            (HERE / "loader_contract.vh").read_text() + "\nendmodule",
        )
        params = f"-set QUAD 1 -set DEFAULT_ROUTE 16'h{route}"
        show = "-show m_saved -show m_state -show m_errors"
    else:
        design = miter(source)
        params = "-set SHARED_DATA 1"
        show = "-show state_vector -show predicted_q -show differences"
    (folder / "miter.sv").write_text(design)
    script = f"""read_verilog -formal -sv miter.sv
chparam -set PROGRAM_ADDRESS_BITS 9 {params} flex_{unit}
hierarchy -check -top flex_{unit}
proc; flatten; opt; check -assert
sat -seq 2 -set-at 2 bad 1 -show-inputs {show} -dump_vcd witness.vcd
"""
    (folder / "run.ys").write_text(script)
    with (folder / "log").open("w") as stream:
        subprocess.run(
            ["yosys", "-s", "run.ys"],
            cwd=folder,
            check=True,
            stdout=stream,
            stderr=subprocess.STDOUT,
        )
    log = (folder / "log").read_text()
    if "Warning:" in log:
        raise RuntimeError("review warnings in " + str(folder))
    if "SAT solving finished - no model found." in log:
        return "UNSAT"
    if (
        "SAT solving finished - model found:" in log
        and (folder / "witness.vcd").exists()
    ):
        return "SAT"
    raise RuntimeError("inconclusive result: " + str(folder))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--campaign", type=Path, required=True)
    cli.add_argument("--jobs", type=int, default=2)
    args = cli.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    loader = ROOT / "src/flex_loader.v"
    if digest(loader) != FROZEN["loader"]:
        raise ValueError("wrong loader version")
    proofs = {}
    for route in PROFILES:
        result = classify(out / route, "loader", loader.read_text(), route)
        if result != "UNSAT":
            raise RuntimeError("loader contract differs at " + route)
        proofs[route] = result
    print("Loader transition proved for all four routes", flush=True)
    campaign = json.loads(args.campaign.read_text())
    for p, h in campaign["sources"].items():
        if digest(ROOT / p) != h:
            raise ValueError("source mismatch: " + p)
    selected = []
    for variant, row in zip(sites(), campaign["mutations"], strict=True):
        meta = variant[0]
        if any(row[k] != v for k, v in meta.items()):
            raise ValueError("mutation list changed")
        if not row["detected_by"]:
            selected.append(variant)

    def run(variant):
        meta, _, source = variant
        name = meta["id"]
        result = classify(out / name, name.split("-")[0], source)
        print(name, result, flush=True)
        return name, result

    with ThreadPoolExecutor(args.jobs) as pool:
        outcomes = dict(pool.map(run, selected))
    paths = [
        HERE / n
        for n in (
            "loader_contract.vh",
            "contract.vh",
            "step.sv",
            "prove.py",
            "campaign.py",
            "survivors.py",
        )
    ] + [ROOT / "src/imem.vh"]
    report = dict(
        loader_difference=proofs,
        campaign_sha256=digest(args.campaign),
        sources={str(p.relative_to(ROOT)): digest(p) for p in paths},
        simulated_survivors=outcomes,
    )
    (out / "survivors.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
