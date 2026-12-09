"""Run the full isolated sampler sweep on the frozen RTL via the production loader."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import csv
import gzip
import subprocess
from stimulus import Trial, batch
from receiver import sampler
from experiments.build7.census.bench import image
from run import compile_model

ROOT = Path("isolated").resolve()
MODEL = ROOT / "model"


def one(item):
    index, row = item
    t = Trial(*[int(row[k]) for k in ["seed", "phase_ps", "ppm", "jitter_ps"]])
    edges, specs = batch([t], 64_000_000)
    # If a transition lands on the same ps as a sample, keep the old value
    # until 1 ps later. This resolves a digital simulation tie, not metastability.
    moved = sum(at % 20_000 == 10_000 for at, _ in edges)
    assert moved == int(row["coincident_edges"])
    text = "".join(f"{at + int(at % 20_000 == 10_000)} {val}\n" for at, val in edges)
    with TemporaryDirectory(dir=ROOT) as tmp:
        d = Path(tmp)
        (d / "0.hex").write_text(image(sampler()))
        (d / "edges.txt").write_text(text)
        status = subprocess.check_output(["vvp", MODEL / "model.vvp"], cwd=d, timeout=60)
        assert b"PASS active=1 words=133" in status
        raw = (d / "pins.csv").read_bytes()
    filename = ROOT / f"{index:04}.csv.gz"
    filename.write_bytes(gzip.compress(raw, compresslevel=2, mtime=0))
    levels = [int(line.split(b",")[1], 16) for line in raw.splitlines()[1:]]
    actual = [(v >> 3) & 1 for u, v in zip(levels, levels[1:]) if v & 4 and not u & 4]
    want = [b >> i & 1 for b in bytes.fromhex(specs[0]["packet"]) for i in range(8)]
    wrong = next((i for i, (a, b) in enumerate(zip(actual, want)) if a != b), None)
    if wrong is None and len(actual) != len(want):
        wrong = min(len(actual), len(want))
    return dict(
        index=index,
        first_wrong=wrong,
        strobes=len(actual),
        aligned=moved,
        agrees=(
            str(wrong if wrong is not None else "") == row["first_wrong_bit"]
            and len(actual) == int(row["strobes"])
        ),
        sha256=sha256(raw).hexdigest(),
    )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    compile_model(MODEL, "rtl", [sampler()])
    with open("sweep.csv") as f:
        cases = list(csv.DictReader(f))
    with ThreadPoolExecutor(4) as pool, (ROOT / "observed.csv").open("w") as f:
        writer = csv.DictWriter(
            f, fieldnames=["index", "first_wrong", "strobes", "aligned", "agrees", "sha256"]
        )
        writer.writeheader()
        for i, report in enumerate(pool.map(one, enumerate(cases))):
            writer.writerow(report)
            if i % 100 == 99:
                f.flush()
                print(i + 1, "RTL frames", flush=True)
