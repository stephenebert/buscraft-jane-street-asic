"""Check the HX711 pad deadline on the final files of a standard Tiny Tapeout run."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from path_budget import registered_driver, measure_paths, sha, unique
from experiments.qualification_8x4.stock_constraints import SIGNOFF_SHA, signoff_from_route

IMAGE = "ghcr.io/librelane/librelane@sha256:af2405f5d48d8fe14d406ecce913811177a95e365e3b625859677307cace2469"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="LibreLane run containing final/ and resolved.json")
    parser.add_argument("output", type=Path, help="new directory for path reports and results")
    parser.add_argument("--lib-dir", type=Path, help="locally restored PDK Liberty directory")
    parser.add_argument("--original-control", action="store_true", help="check the original, untightened route")
    args = parser.parse_args()
    run, out = args.run.resolve(), args.output.resolve()
    final = run / "final"
    resolved = json.loads((run / "resolved.json").read_text())
    if (resolved["PDK"], resolved["STD_CELL_LIBRARY"], resolved["CLOCK_PERIOD"]) != (
        "ihp-sg13cmos5l", "sg13cmos5l_stdcell", 25
    ):
        raise ValueError("unexpected PDK, cell library or clock period")
    lib = args.lib_dir or Path(resolved["PDK_ROOT"]) / resolved["PDK"] / "libs.ref/sg13cmos5l_stdcell/lib"
    net = unique((final / "nl").glob("*.nl.v"))
    spef = unique((final / "spef/nom").glob("*.spef"))
    pnr_sdc = unique((final / "sdc").glob("*.sdc"))
    # The exported SDC contains the place-and-route objective. Score the pad
    # with the stock signoff constraints, which allow 10 ns at either interface.
    out.mkdir(parents=True, exist_ok=False)
    if args.original_control:
        if sha(pnr_sdc) != SIGNOFF_SHA:
            raise ValueError("unexpected original control constraints")
        signoff = pnr_sdc
    else:
        signoff = out / "signoff.sdc"
        signoff.write_text(signoff_from_route(pnr_sdc.read_text()))
    circuit = net.read_text()
    report = dict(
        netlist=sha(net), spef=sha(spef), signoff_sdc=sha(signoff), routing_sdc=sha(pnr_sdc),
        capture=registered_driver(circuit, "engines[0].core.input_meta[0]"),
        launch=registered_driver(circuit, "engines[0].core.pins[1]"),
        clock_ns=25, response_core_cycles=3, tool_image=IMAGE, corners={},
    )
    measure_paths(final, lib.resolve(strict=True), out, net, spef, signoff, IMAGE, report, digits=6)
    subprocess.run(
        [sys.executable, HERE / "review_paths.py", out, net, "--implementation", "prepared"], check=True
    )
    worst = max(corner["upper_bound_ns"] for corner in report["corners"].values())
    print(f"HX711 worst bound {worst:.6f} ns, margin {100 - worst:+.6f} ns")
    if worst > 100:
        raise SystemExit("HX711 exceeds its 100 ns deadline")


if __name__ == "__main__":
    main()
