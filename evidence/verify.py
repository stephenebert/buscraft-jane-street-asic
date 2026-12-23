"""Recheck the three sets of recordings without writing into the checkout."""

import hashlib
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
# Archive name, extracted directory, SHA-256 of the complete ZIP.
RECORDINGS = (
    ("linux-evidence.zip", "linux-evidence",
     "43b5829163ee07284eea4e6055d918c7f51d757035ca763f080c3435a0821b18"),
    ("quad-evidence.zip", "quad",
     "5255a20d331046e9b94c62e193575280c2480bb36dfd8e991b3d59110fb48515"),
    ("stateful-evidence.zip", "stateful-evidence",
     "d064c5142cd4b3cd6441ce4a64cd45b01487d266dea56afab16ec449b9522f61"),
)


def main():
    if not __debug__:
        sys.exit("Run without -O or PYTHONOPTIMIZE. The checkers use assertions.")
    for name, folder, expected in RECORDINGS:
        print(f"Checking {name}", flush=True)
        archive = HERE / name
        if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
            sys.exit(f"{name} failed its SHA-256 check")
        with TemporaryDirectory() as scratch:
            with ZipFile(archive) as z:
                z.extractall(scratch)
            subprocess.run(
                [sys.executable, "-B", "verify.py"],
                cwd=Path(scratch) / folder,
                check=True,
            )
    print("PASS  Linux, four concurrent replies and twelve single-engine programs.")


if __name__ == "__main__":
    main()
