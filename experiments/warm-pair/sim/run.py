"""Run Icarus with a clock wire check for every annotated simulation."""

from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import os
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPO = ROOT.parents[1]
SUPPORT = REPO / "experiments/wire-delay"
sys.path.insert(0, str(SUPPORT))
import wire_delay

IVERILOG = os.environ.get("IVERILOG", "iverilog")
VVP = os.environ.get("VVP", "vvp")
VIEWS = {
    "slow": "nom_slow_1p08V_125C",
    "fast": "nom_fast_1p32V_m40C",
    "typ": "nom_typ_1p20V_25C",
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def calibrate():
    return wire_delay.calibrate(IVERILOG, VVP)


@contextmanager
def _command(model, work):
    if model not in ("rtl", *VIEWS):
        raise ValueError("Expected rtl, slow, fast or typ")
    meta = json.loads((work / "build.json").read_text())
    exe = work / ("rtl.vvp" if model == "rtl" else "timed.vvp")
    if digest(exe) != meta["outputs"][exe.name]:
        raise ValueError(f"Changed executable: {exe}")
    args = [VVP, str(exe)]
    if model == "rtl":
        yield args
        return
    sdf = work / (VIEWS[model] + ".sdf")
    if digest(sdf) != meta["outputs"][sdf.name]:
        raise ValueError(f"Changed timing view: {sdf}")
    with wire_delay.verified_sdf(sdf, iverilog=IVERILOG, vvp=VVP) as view:
        if view.mode != meta["calibration"]:
            raise ValueError("Simulator calibration changed")
        yield [*args, *view.plusargs]


def command(model):
    """Use with command(model) as args, keeping the context until vvp exits."""
    return _command(model, HERE)
