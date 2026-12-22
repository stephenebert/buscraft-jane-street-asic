# SPDX-License-Identifier: Apache-2.0
"""Replay one fixture and compare every pin against its saved recording."""

import argparse
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

from records import ROOT, REPO, CONTROLS, SPI, Receipts, digest, load


sys.path.insert(0, str(REPO / "experiments/wire-delay"))
from check import prepare_models
import wire_delay


def arguments():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("view", choices=(*CONTROLS, "slow", "typ", "fast"))
    ap.add_argument("--pair", choices=SPI, help="reproduce a historical paired SPI fixture")
    ap.add_argument("--physical", type=Path, help="Build 7 physical ZIP for a guarded timed run")
    ap.add_argument("--models", type=Path, help="directory of exact archived gate-level inputs")
    ap.add_argument("--wire-models", type=Path, help="directory of exact archived spi_units SDFs")
    ap.add_argument("--out", required=True, type=Path, help="new scratch directory")
    ap.add_argument(
        "--prepare-only", action="store_true", help="check inputs and print commands only"
    )
    a = ap.parse_args()
    if a.view in CONTROLS and a.pair:
        ap.error("paired controls have timed views only")
    if a.physical:
        if a.view in CONTROLS or a.pair == "spi_control" or a.models or a.wire_models:
            ap.error("--physical is for timed views and optional --pair spi_units only")
        if a.prepare_only:
            ap.error("guarded runs must execute the wire check, omit --prepare-only")
        return a
    if a.view != "rtl" and not a.models:
        ap.error("gate runs require --models")
    if bool(a.wire_models) != (a.pair == "spi_units"):
        ap.error("--wire-models is required for spi_units only")
    return a


def checked(path, expected):
    if digest(path.read_bytes()) != expected:
        raise ValueError(f"Wrong input {path}")
    return path.resolve()


def replay(a):
    if not __debug__:
        raise RuntimeError("replay verification requires assertions")
    db = Receipts()
    timed = a.view not in CONTROLS
    corners = load(ROOT / "routes/routes.json")["corners"]
    corner = next((k for k in corners if k.startswith(a.view + "_")), None)
    reference = db.job(corner if a.pair else a.view, a.pair)
    source = db.get("source.json")
    target = "timed" if timed else a.view
    archived = db.get(a.pair + "/compile.json") if a.pair else source["commands"][target]
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    if a.pair:
        work = out / a.pair / "runs" / corner
        work.mkdir(parents=True)
        (out / a.pair / "commands.txt").write_bytes(db.files["spi_control/commands.txt"])
        (out / "spi").mkdir()
        for name in ("base.hex", "pilot.hex"):
            shutil.copyfile(ROOT / "spi" / name, out / "spi" / name)
        bench = ROOT / a.pair / "paired.sv"
        outputs = ("base.pins", "pilot.pins")
    else:
        work = out
        grid = a.view if timed else "slow"
        (work / "input.txt").write_bytes(db.files[f"predictions/{grid}.txt"])
        for name in ("jtag.hex", "microwire.hex"):
            shutil.copyfile(ROOT / "fresh/targets" / name, work / name)
        bench = ROOT / "bench/tb.sv"
        outputs = ("edges.txt",)

    if a.physical:
        # The old wrapper only calls $sdf_annotate. Change its scope to
        # match the direct 1 ps calibration, leaving all stimulus as is.
        guarded = work / "guarded.sv"
        src = bench.read_text()
        if a.pair:
            guarded.write_text(wire_delay.instrument(src))
        else:
            if src.count("1ns/1ps") != 1:
                raise ValueError("unexpected outer timescale")
            src = src.replace("1ns/1ps", "1ps/1ps")
            guarded.write_text(wire_delay.instrument(src, dut="bench.dut"))
        bench = guarded
        a.models = out / "models"
        a.models.mkdir()
        sources, views = prepare_models(a.physical, a.models)
        models = {Path(p).name: Path(p) for p in sources}
    hashes = {Path(k).name: v for k, v in source["inputs"].items()}
    top = "timing" if a.pair == "spi_units" else "ns_top"
    compile_cmd = ["iverilog", "-g2012", "-s", top, "-I", ROOT.parent / "hx711_timing"]
    if not a.pair:
        compile_cmd.extend(["-I", REPO / "src"])
    compile_cmd.extend(
        ["-DTIMED", "-gspecify", "-ginterconnect", "-Tmax"] if timed else ["-DFUNCTIONAL"]
    )
    compile_cmd.extend(["-o", "run.vvp"])
    for item in archived[archived.index("-o") + 2 : -1]:
        name = Path(item).name
        path = REPO / "src" / name if "/src/" in item else REPO / "test/models/ihp" / name
        if not path.exists():
            path = models[name] if a.physical else a.models / name
        compile_cmd.append(checked(path, hashes[name]))
    compile_cmd.append(bench)
    run_cmd = ["vvp", "run.vvp"]
    if timed:
        sdf = "nom_" + corner + ".sdf"
        if a.pair == "spi_units" and not a.physical:
            external = db.get("spi_units/freeze.json")["external"]
            sha = next(h for k, h in external.items() if k.endswith("/" + sdf))
            path = checked(a.wire_models / sdf, sha)
        else:
            path = checked(a.models / sdf, hashes[sdf])
        run_cmd.append("+SDF=" + str(path))
    print("Fixture", a.pair or "JTAG/Microwire", a.view, flush=True)
    if a.prepare_only:
        print("cd", shlex.quote(str(work)))
        print(shlex.join(map(str, compile_cmd)))
        print(shlex.join(run_cmd))
        return
    for cmd, log in ((compile_cmd, "compile.log"), (run_cmd, "run.log")):
        with (work / log).open("xb") as f:
            launch = wire_delay.run_verified if a.physical and cmd is run_cmd else subprocess.run
            launch(cmd, cwd=work, stdout=f, stderr=subprocess.STDOUT, check=True)
    if a.physical:
        lines = (work / "run.log").read_text().splitlines()
        skipped = views["nom_" + corner]["skipped_sections"]
        messages = [x for x in lines if x.startswith("SDF WARNING:")]
        if len(messages) != skipped or not all(x.endswith("TIMINGCHECK not supported.") for x in messages):
            raise ValueError("different SDF diagnostics")
        print("Clock wire verified in the timed executable.")
    for name, data in zip(outputs, reference):
        assert (work / name).read_bytes() == data, f"Difference in {work / name}"
    print("Pin traces match byte for byte. See", work / "run.log")


if __name__ == "__main__":
    replay(arguments())
