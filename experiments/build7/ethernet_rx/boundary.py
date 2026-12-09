"""Repeat the sampler at 20 launch phases per point on all implementation views."""

from run import run
from stimulus import Trial
from sweep import PHASES


def profile():
    # A paired nominal rate test surrounds the first model sweep with
    # mismatches. Two additional tests apply frequency error at 5 ns jitter.
    return [
        Trial(101, phase, rate, amplitude)
        for rate, amplitude in [(-100, 5000), (100, 5000), (0, 5000), (0, 6000)]
        for phase in PHASES
    ]


if __name__ == "__main__":
    run("boundary", ["fast", "slow", "typ", "rtl", "gates"], profile(), single=True)
