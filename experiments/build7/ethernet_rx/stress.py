"""Stress the same minimum frame and check error containment on the full receiver."""

from run import run
from stimulus import Trial
from sweep import PHASES


def limit():
    # Chosen from the digital sampler sweep: first wrong bit at 192.
    return [Trial(101, 5500, 0, 5000), Trial(101, 5500, 0, 6000), Trial(101, 5500, 0, 5000)]


def phases():
    return [Trial(101, phase, rate, 5000) for rate in (-100, 100) for phase in PHASES]


if __name__ == "__main__":
    run("limit", ["rtl", "gates"], limit())
    run("phases", ["rtl"], phases())
