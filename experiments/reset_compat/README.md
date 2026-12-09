# Isolated default-SDK reset compatibility experiment

This is a feasibility experiment, **not a replacement for the verified ASIC**.
It asks whether a small top-level reset qualifier can remember a reset pulse
that occurs entirely while the project clock is stopped, without changing the
separate enable/disable retention contract. Organizer guidance accepts our
documented controller-managed sequence and recommends default-SDK compatibility
where practical; see [the clarification](../../docs/archive/notes/organizer-reset-clarification.md).

The frozen baseline is identified by exact SHA-256 values in `run.py`, not by the
current repository commit alone. No production RTL, existing test, stored result,
FPGA wrapper, Pico firmware or other work in progress is edited by this runner.
The generated candidate exists only in the fresh output directory. The unchanged
`programmable_output.v` is shared by all variants.

## Candidate and contract

The candidate adds two flops with asynchronous active-low assertion and a
two-rising-edge release shift register. Raw reset AND the second stage form the
qualified reset. Qualified reset replaces raw reset in the core connection,
loader reset, request eligibility and all three output masks. `ena` remains
separate: a sampled disable stops execution but retains program validity, while
reset invalidates it. A purely synchronous qualifier is the deliberately faulty
control: delay alone cannot capture a pulse that misses every clock edge.

Raw reset immediately masks outputs. After raw release, no clocks means outputs
stay masked. At the first resumed rising edge, the core and loader reset and
outputs stay masked. They reset again at the second edge; after that edge the ACK
output becomes enabled at zero and the protocol pins remain undriven. The host
must keep REQ=0 through startup and begin its normal bundled-data loader traffic
only after those two edges. This does not initialize arbitrary floating host
wires, automatically load a program, or issue START.

This records the pulse and resets synchronous state on resumed edges; it does
not convert every core register to asynchronous reset. It does not solve an
unsampled `ena` pulse, nor does it establish behavior without any reset event.

## Reproduce locally

From the repository root, using the already-installed local tools:

```sh
.venv/bin/python experiments/reset_compat/run.py \
  --output build/reset-compat-01 --generic-synthesis
```

The output directory must not exist. Pick a new name for another run. No network,
hardware access or new tool installation is involved. Generic synthesis is
optional; omit its flag to run only the digital simulations. The runner records
source and tool hashes, exact commands, generated RTL, logs, public-pin waveforms
and optional generic netlists/statistics in `report.json`. Existing baseline
source identity is checked before and after the experiment.

## Demonstration and falsification

Every workload uses the actual top-level command/data/REQ/ACK loader. Checks use
only status, output data, output enables and pull-up-resolved external pins.
There are no hierarchical reads, forced internal values or direct memory writes.

The common default-SDK endpoint test first establishes a known active P0-low
program, stops the clock, asserts reset for 2 ms, releases reset without a clock,
then resumes four cycles. The obligation is idle status, idle ACK and released
protocol pins. The accepted outcomes are:

| Run | Required outcome |
| --- | --- |
| Frozen baseline, existing controlled-reset contract | All original 21 cases pass |
| Frozen baseline, stopped-clock reset | Fails `DEFAULT_SDK_STOPPED_CLOCK_RESET_REQUIRED` |
| Candidate, same stopped-clock reset | Idle, invalid old program, successful replacement program |
| Candidate, public-pin matrix | All 24 cases pass in the required order |
| Synchronous-capture control, stopped-clock reset | Fails the same named obligation as the baseline |

The candidate matrix includes running P0-low and paused P1/P2-low programs;
assertion/release while the clock is parked low or high at three phase offsets;
the no-clock release interval and exact two-edge mask progression; a second reset
pulse after the first release edge; a reset sampled with clock running; program
invalidation, replacement loading without early execution and explicit restart;
sampled enable retaining program validity; unchanged unsampled-enable retained
state; reset/enable release in either order; and an interrupted request with a
staged low byte whose stale commit must be discarded. Negative controls must exit
nonzero at the named obligation, not time out or merely omit a success marker.

This can disprove the candidate's usefulness immediately: if the known-active
stopped-clock case retains its drive/status, or if preserving reset capture erases
code on enable-only disable, the proposed small change fails its purpose.

## What a passing result does not establish

The test is finite, digital RTL simulation. It has no mapped-cell timing, SDF,
metastability, reset pulse-width, recovery/removal, pad or power-up model. Neither
the stage attributes nor generic Yosys cell counts establish placement, reset
distribution, target-cell area or physical timing. There is no new physical
signoff and the baseline's passing GDS evidence does not apply to this candidate.

The initial replay permits REQ=0 and exclusive controller ownership, as in the
documented helper. It does not execute the MicroPython SDK on actual boards.
The old baseline bench is run unchanged only against the baseline; its immediate
post-release ACK-enable expectation intentionally differs from the candidate's
two-edge delay. A production change would require an updated host contract,
broader protocol/loader regressions, FPGA-wrapper latency review, mapped/reset
timing checks and fresh physical implementation before promotion.
