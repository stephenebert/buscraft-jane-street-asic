"""Materialize the simulation-only edge-shift candidate from the qualified core."""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[1] / "hardware/build3/src/flex_core.v"
BASE_SHA256 = "99caff2bcd0daf19fc7cf9e64e27409d9a60257445b2ef505e833f1cc7c514e5"


def edge_shift(src, level, dst):
    """Shift TX bit zero to dst on the next observed edge of src."""
    if any(type(pin) is not int or pin not in range(4) for pin in (src, dst)):
        raise ValueError("src and dst must be logical pins in 0..3")
    if type(level) is not int or level not in (0, 1):
        raise ValueError("level must be 0 or 1")
    return 0x8100 | dst << 3 | level << 2 | src


def materialize(output):
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != BASE_SHA256:
        raise ValueError("core differs from the qualified baseline")
    output = Path(output).resolve()
    if output == SOURCE or output.is_relative_to(SOURCE.parent):
        raise ValueError("use an experiment build directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        candidate = Path(tmp) / "src/flex_core.v"
        candidate.parent.mkdir()
        candidate.write_bytes(SOURCE.read_bytes())
        env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(output.parent))
        subprocess.run(
            ["git", "apply", "--no-index", str(HERE / "edge_shift.patch")],
            cwd=tmp,
            env=env,
            check=True,
        )
        if hashlib.sha256(candidate.read_bytes()).hexdigest() == BASE_SHA256:
            raise RuntimeError("patch was not applied")
        candidate.replace(output)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    materialize(parser.parse_args().output)
