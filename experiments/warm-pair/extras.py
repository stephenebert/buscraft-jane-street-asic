"""Second series, extra controls separated from the pre-registered pair."""

from pathlib import Path
import sys
from trial import ROOT, active, writejson, sig
from multi.adapter import scan

SCHEDULE = {
    "a": (1, 1),
    "b": (2, 2),
    "both": (3, 3),
    "reverse": (2, 3),
    "near": (1, 3),
    "zero": (1, 1),
}
if __name__ == "__main__":
    assert (
        sig(ROOT / "extras.sha256")
        == "a8951a9b3c2cd3de09ab7d629c5156a28740aaa30cfe087fb1c9b98c711e63e0"
    )
    version, case = sys.argv[1:]
    work = ROOT / "supplemental" / f"{version}_{case}"
    with active(work, "rtl", case) as exchange:
        raw = scan(exchange, work / "linux", version, *SCHEDULE[case])
        print("LINUX", version, case, raw, flush=True)
        writejson(work / "sysfs.json", raw)
