"""Replay the HX711 deadline at three extracted corners and SPI at the slow corner."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from experiments.prepared_bit.path_budget import sha, unique, verify_rtl_sources  # noqa: E402


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--attempt", type=Path, required=True)
    p.add_argument("--models", type=Path, required=True)
    p.add_argument("--prepared", action="store_true")
    p.add_argument("--identified", action="store_true", help="use the prepared-edge RTL with hardware ID 4")
    p.add_argument("--jobs", type=int, choices=(1, 2, 3, 4), default=2)
    a = p.parse_args()
    prepared = a.prepared or a.identified
    for variable, default in (("IVERILOG", "iverilog"), ("VVP", "vvp")):
        tool = os.environ.get(variable, default)
        if shutil.which(tool) is None:
            p.error(f"cannot find {tool}; add it to PATH or set {variable} to its executable")
    attempt, out = a.attempt.resolve(), a.output.resolve()
    sta = unique((attempt / "run").glob("*-openroad-stapostpnr/state_out.json"))
    state = json.loads(sta.read_text())
    net = attempt / Path(state["nl"]).relative_to("/out")
    corners = {
        name: attempt / Path(path).relative_to("/out")
        for name, path in state["sdf"].items()
    }
    if len(corners) != 3:
        raise ValueError("expected three final SDF views")
    prep = json.loads((attempt / "preparation.json").read_text())
    rtl_sha256 = verify_rtl_sources(prep["inputs_sha256"], prepared, a.identified)
    slow = unique(k for k in corners if k.startswith("nom_slow_"))
    cases = [
        ("hx711", None),
        ("spi", None),
        ("spi", slow),
        *(("hx711", k) for k in sorted(corners)),
    ]
    if not prepared:
        cases.append(("spi-early", slow))
    out.mkdir(parents=True, exist_ok=False)

    def run(case):
        protocol, corner = case
        folder = out / (protocol + "-" + (corner or "functional"))
        cmd = [
            sys.executable,
            "-B",
            HERE / "replay.py",
            folder,
            "--netlist",
            net,
            "--models",
            a.models.resolve(),
            "--protocol",
            "spi" if protocol == "spi-early" else protocol,
        ]
        if protocol == "spi-early":
            cmd.append("--send-early")
        if prepared:
            cmd.append("--prepared")
        if protocol == "hx711":
            cmd.append("--phase-matrix")
        if corner:
            cmd.extend(["--sdf", corners[corner]])
        proc = subprocess.run(
            cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
        (out / (folder.name + ".log")).write_text(proc.stdout)
        return folder.name, proc.returncode

    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        statuses = dict(pool.map(run, cases))
    report = dict(
        core_sha256=rtl_sha256["flex_core.v"],
        rtl_sha256=rtl_sha256,
        netlist_sha256=sha(net),
        sdf_sha256={k: sha(v) for k, v in corners.items()},
        simulation_exit=statuses,
        stage_sha256=sha(sta),
        results={
            k: sha(out / k / "result.json")
            for k in statuses
            if (out / k / "result.json").is_file()
        },
    )
    (out / "matrix.json").write_text(json.dumps(report, indent=2) + "\n")
    print(statuses)
    return int(any(statuses.values()))


if __name__ == "__main__":
    sys.exit(main())
