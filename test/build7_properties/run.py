# SPDX-License-Identifier: Apache-2.0
"""Prove two Build 7 safety properties and require both deliberate faults to fail."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "src"
TOP = "tt_um_stephen_ebert_flex6"


def check(folder, name, faulty):
    folder.mkdir()
    router = name == "router"
    design = (SRC / ("flex_top_6.v" if router else "shared_sram.v")).read_text()
    if faulty:
        before, after = (("conflicts(proposed, peer_pads)", "1'b0") if router else
                         ("4'b0001 << owner", "4'b0010 << owner"))
        if design.count(before) != 1:
            raise ValueError("unexpected mutation site")
        design = design.replace(before, after)
    if design.count("endmodule") != 1:
        raise ValueError("expected one module")
    assertions = (HERE / f"{name}.vh").read_text()
    (folder / "dut.v").write_text(design.replace("endmodule", assertions + "\nendmodule"))
    script = []
    if router:
        script += ["read_verilog -lib flex_core.v shared_sram.v",
                   "read_verilog -formal flex_loader.v"]
    else:
        script += ["read_verilog -lib imem.vh"]
    for path in ("flex_core.v", "shared_sram.v", "flex_loader.v") if router else ("imem.vh",):
        (folder / path).write_bytes((SRC / path).read_bytes())
    script += ["read_verilog -formal dut.v",
               "hierarchy -check -top " + (TOP if router else "shared_sram"),
               "proc; flatten; opt_clean",
               "delete t:flex_core t:shared_sram" if router else "delete t:RM_IHPSG13_1P_*",
               "async2sync; chformal -lower; opt; setundef -undriven -anyseq; opt_clean",
               "sat -set-assumes -prove-asserts " +
               (("-seq 18 -show ownership -show-inputs -dump_vcd failure.vcd -falsify" if router else
                 "-seq 514 -set active 1 -set-at 1 active 0 -show slot "
                 "-show expected -show remaining -dump_vcd failure.vcd -falsify")
                if faulty else "-seq 2 -tempinduct -maxsteps 4 -verify")]
    (folder / "prove.ys").write_text("\n".join(script) + "\n")
    with (folder / "log").open("w") as log:
        subprocess.run(["yosys", "-s", "prove.ys"], cwd=folder, check=True,
                       stdout=log, stderr=subprocess.STDOUT)
    text = (folder / "log").read_text()
    needle = "model found: FAIL!" if faulty else "Induction step proven: SUCCESS!"
    if needle not in text:
        raise RuntimeError(f"missing expected result in {folder}")
    if faulty and not (folder / "failure.vcd").is_file():
        raise RuntimeError("missing control counterexample")
    return "counterexample found as expected" if faulty else "proved by temporal induction"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    folder = parser.parse_args().out.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    files = [SRC / name for name in ("flex_top_6.v", "flex_loader.v", "flex_core.v",
                                     "shared_sram.v", "imem.vh")]
    files += [HERE / name for name in ("run.py", "router.vh", "slots.vh")]
    result = {"sources_sha256": {str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
                                 for p in files}}
    for name in ("slots", "router"):
        for faulty in (False, True):
            case = name + ("-control" if faulty else "")
            result[case] = check(folder / case, name, faulty)
            print(case, result[case], flush=True)
    (folder / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
