"""Replay the 80-frame sweep on both sides of exact clock coincidences."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
from run import simulate
from boundary import profile
from receiver import sampler


def replay(case):
    shift, model = case
    dest = Path("early" if shift < 0 else "late").resolve()
    shutil.copytree(Path("boundary/models") / model, dest / "models" / model)
    simulate(dest, model, [sampler()], profile(), True, shift)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Checks require assertions")
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(replay, [(s, m) for s in (-1, 1) for m in ("rtl", "gates")]))
