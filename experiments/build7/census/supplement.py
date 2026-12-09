# SPDX-License-Identifier: Apache-2.0
"""Public stress inputs outside the draw. Test bit stuffing and an accelerated minute."""

from pathlib import Path
import sys
from . import dcf77, usb_signalling, run
from .bench import Bench, base

CASES = {
    "stuff": ("usb_signalling", usb_signalling, (255, 127)),
    "clock": ("dcf77", dcf77, (34, 59)),
}


def decode(name, rows):
    if name == "clock":
        scaled = [(t * dcf77.SCALE, h, d, p, o) for t, h, d, p, o in rows]
        return run.decode(scaled, "dcf77", {"data": 0}, step_ns=1_000_000)
    return run.outside("usb_signalling", rows, usb_signalling)


def main(out):
    bench = Bench(out / "models")
    for name, (_, fw, values) in CASES.items():
        words = fw.build(*values)
        for choice in range(2):
            directory = out / name / str(choice)
            rows = bench.compare(words, run.stimulus(choice, fw.END_NS), directory)
            base.save(directory / "decoded.json", decode(name, rows))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
