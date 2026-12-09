# Causal sharing for a virtual peripheral population

September 19, 2026. This is a working restricted algorithm, retained as research.
The [hardware](frontier-hardware.md) and [transition-cache](transition-cache-comparison.md)
comparisons do not support selecting it as the main ASIC contribution. Physical
timing and originality remain unestablished.

## Contribution being tested

Execute a family of simultaneously active peripherals without stepping every
member on every accepted edge. Keep their different acceptance times explicit,
share the state transitions they would perform, and compute their combined
open-drain output directly. The resulting bus feeds back into the same family.

This differs from the retired passive observer: it cannot wait for future input
before deciding an output. It also differs from a sweep of alternative devices:
all represented participants coexist on one bus. It must never be sold as the
behavior of one device with an uncertain parameter.

The prototype is [causal_frontier.py](../../../experiments/causal_frontier.py). Its
reference is the independently structured [indexed population](causal-population.md).

## Exact restrictions

- Two raw wires and consecutive integer filter thresholds theta = 1..N.
- Each participant uses the same theta on both wires, with known high initial inputs.
- Identical initial state and a pure, programmable transition function of the
  previous state, previous accepted pins and new accepted pins.
- No independent device timers, external side effects, analog behavior or
  participant-specific application parameters in that function.
- Outputs are pull-low intents. All participants have one common fixed
  transport delay L. Previously issued commands are not canceled by newer commands.
- Existing filter deadlines expire before new raw changes at the same tick.

These restrictions permit a compact exact representation. Arbitrary receiver
models or independently varying SCL/SDA delays are not covered.

## Mechanism and correctness argument

A region [l,h] stores one base context and up to two provisional successor
contexts. A context includes protocol state, accepted pins and commanded drives.
The two candidates come from the most recent raw edge on each wire. Their
acceptance times are a+theta and b+theta, so their order is independent of theta.
Equal anchors are processed together.

As time passes, the accepted state changes along moving boundaries in theta.
The engine need not visit every boundary crossing. On a raw change at tick t,
it splits each old region at the at-most-two boundaries theta=t-anchor,
materializes the states already committed, merges equal adjacent states, then
rebuilds remaining candidates from those states.

Rebuilding is essential. If a pending SDA START is canceled, a predicted SCL
transition computed from that START must also be reconsidered. The tests include
that cross-wire counterexample.

For a pull-low phase lasting [a+theta,b+theta), its union over a region is:

```text
union(theta=l..h) [a+theta,b+theta) = [a+l,b+h)
```

Consecutive integer thresholds and b-a >= 1 make adjacent intervals touch or
overlap. This elementary identity lets the output calendar represent the phase
with two endpoints. It is exact here because every represented device is
present, so their pull-low intents really are ORed together.

At each tick, committed aggregate command changes enter a separate transport
queue. Delaying the aggregate is sufficient because:

```text
OR_i command_i(t-L) = aggregate_command(t-L)
```

Only future uncommitted command plans are canceled. Already committed transport
events survive. Rebuilding may change internal coverage counts but cannot change
their current zero/nonzero meaning. The implementation checks this invariant.

Induction over raw changes and scheduled command endpoints then preserves every
participant's accepted pins, state, command, delayed drive and resolved bus.
This is a written argument supported by finite tests, not a machine-checked proof.

## Reproducible evidence

Thirteen tests cover 4,096 length-six two-wire histories at each of L=0,1,3,
100 longer randomized 64-participant traces, 100 seeded random transition tables
at three latencies, equal-time edges, cancellation, delayed commands and I2C.
An additional 4,096 length-twelve single-wire histories have forty-tick tails
for active two-wire feedback at N=4, L=3. A directed case closes several feedback
rounds at the largest threshold. This is not exhaustive two-wire depth-twelve coverage.
Every captured participant state and bus tick is compared with the indexed model.
The finite history checks do not prove arbitrary feedback depth.

At L=3, the clean I2C payload `AB FF` gives:

| Participants | Indexed decoder calls | Shared decoder calls | Region visits | Peak regions |
| --- | ---: | ---: | ---: | ---: |
| 1 | 74 | 74 | 223 | 1 |
| 8 | 592 | 78 | 229 | 2 |
| 32 | 2,368 | 78 | 229 | 2 |
| 64 | 4,634 | 78 | 232 | 2 |

The 64-participant run schedules 22 signed endpoint contributions and applies
six aggregate output changes. ACK assertions visibly change SDA and feed back
into the decoders. Counts include speculative decoder calls, canceled work,
materialization and scheduling visits. They exclude callback internals and
diagnostic expansion. They are not instruction counts or measured speedups.

The adversarial case creates 64 distinct regions. Both models execute 4,160
decoder transitions, while the shared version additionally visits regions
12,670 times. Sharing can lose its advantage completely.

[frontier_results.json](../../../experiments/frontier_results.json) records source
hashes, work counts and the following endpoint counterexample.

## Why sampling only the extreme thresholds can miss behavior

A synthetic addressed write of `55` contains SCL-low glitches [2963,2965) and
[3443,3448), with a base waveform phase of 80 ticks. At L=3:

- With only theta=1 and theta=64, the slowest target receives `55`.
- Adding theta=3 makes the slowest target receive `54`.
- At the first bus difference, tick 4080, theta=3 is the sole SDA-low driver.
  Its shifted ACK overlaps another target's final data bit.
- The full 1..64 population also produces this difference and matches the
  indexed model exactly. It peaks at five regions.

Three participants suffice for this example. It refutes endpoint sufficiency;
it does not establish a need for 64 physical parts, a normal same-address board
topology, or a failure of a real controller. A valid application needs more
than this synthetic example.

## A legitimate broadcast application and its limits

[I2C General Call](https://www.nxp.com/docs/en/user-guide/UM10204.pdf), sections
3.1.13-14, intentionally lets several devices receive and acknowledge address
zero. The standard defines `06` for reset/address programming and `04` for
address programming without reset. It also explicitly explains that another
target's ACK can hide a NACK. Neither broadcasting nor ACK masking is new.

This topology exists in products. The [NXP PCA9685 datasheet](https://www.nxp.com/docs/en/data-sheet/PCA9685.pdf)
describes up to 62 devices on one bus, common All Call/Sub Call addresses and
General Call software reset. This establishes a use for multi-target broadcast
testing. Our callback is not a PCA9685 model, and no failure of that part is claimed.

[general_call_witness.py](../../../experiments/general_call_witness.py) adds a target
that recognizes only `04` and `06` as second bytes. Unsupported bytes do not
produce data ACKs. The fixed controller sends `06`, with a 15-tick phase,
three-tick output latency and SCL-low glitches [741,745) and [783,789).

| Configuration | theta=5 decoded byte | theta=7 decoded byte | Controller data ACK |
| --- | --- | --- | --- |
| Each target tested alone | `06` | `06` | ACK for theta=5; NACK for theta=7 |
| Both targets together | `06` | `04` | ACK |

At tick 832, theta=5's ACK holds SDA low while theta=7 samples a data bit.
The exact two-target timeline is:

| Tick | Event |
| ---: | --- |
| 740 | theta=5 accepts its seventh data bit, changing partial `01` to `03`. |
| 794 | theta=5 accepts its eighth data bit and completes `06`. |
| 803 | theta=5's delayed ACK starts pulling SDA low. |
| 832 | theta=7 accepts its seventh data bit. The peer changes partial `01` to `02`; alone it becomes `03`. The controller samples its ACK here. |
| 848 | theta=5's applied ACK releases SDA. |
| 877 | theta=7 uses the STOP preamble's clock rise as its eighth bit, completing `04`; alone it completes `06`. |

The two short low glitches make theta=7 miss two intended data-clock rises.
The first low pulse need not itself pass a filter to cancel an unfinished high
qualification. Counting only extra accepted pulses would miss this mechanism.
Theta=5 is the sole low driver at tick 832 in the two-target reduction; theta=5
and theta=6 both drive low in the full population.

The full eight-target population likewise contains `04`, while the eight
singleton sweeps contain only `06` and `07`. Every frame matches the independent
reference, indexed model and shared model.

The unexpected byte completes on the STOP preamble's SCL rise and receives no
subsequent ACK clock. This is decoded-byte corruption plus a masked NACK, not
an acknowledged or executed wrong command. The singleton NACK already exposes
a transaction problem, so the experiment does not show that isolated testing
finds no fault. What it adds is the causal interaction and a different byte.

Five tests cover the fixture, unsupported-command behavior, disabled contexts,
the two-target reduction and the ACK distinction. Clean eight-target execution
uses 46 shared decoder calls versus 352 indexed calls; the glitched case uses
70 versus 362, with four regions at its peak. Two ordinary target engines can
reproduce this known pair. The specialized architecture must justify itself
for exploring larger families, not by claiming that this example needs it.

These are integer-tick simulations. No nanosecond correspondence, device reset,
real controller implementation or physical bus validation has been demonstrated.

## Closest prior work and the remaining claim

[McDonald and Bryant, DAC 2000](https://www.cecs.uci.edu/~papers/compendium94-03/papers/2000/dac00/pdffiles/16_1.pdf)
already group equal-result events occurring at different times, evaluate their
fanout together and split groups to preserve ordering. That is a direct
predecessor of execution sharing across time. We do not claim this principle.

[Linderman and Leeser, ICCAD 1994](https://doi.org/10.1109/ICCAD.1994.629774)
describe symbolic and correlated delays, overlapping events and event-order
detection in the author-uploaded abstract. Only the abstract was inspected.
[AFTA, DATE 1998](https://past.date-conference.com/files/proceedings/1998/pdffiles/04d_1.pdf)
also models waveform families and reevaluates pending outputs as input changes.

The possible contribution is the exact restricted representation, cancellation
rule and aggregate output construction for interacting live peripherals, with
work following actual region fragmentation rather than every filter maturity.
A bounded search found no direct implementation of that complete specialization.
That does not establish a first invention. A useful mapped implementation and
an honest comparison are still needed before making a hardware novelty claim.

## Hardware feasibility gate

For R old regions, materialization produces R' <= min(N,R+2), followed by up to
2R' callback evaluations. The tighter bound follows because every pending event
uses one of the two current global raw-edge anchors: the only possible cuts are
`theta=t-edge0+1` and `theta=t-edge1+1`, and each cut splits at most one existing
region. Per-region copies of those anchors are therefore redundant.
Each region can need three complete contexts, roughly
3R(S+4) bits for an S-bit protocol state before timestamps, bounds and scheduling.
The current eager algorithm can have only one modeled tick before its earliest
new command. The small indexed dispatcher's mapped area does not measure any
of this machinery.

A deliberately lagged planner could use part of the configured transport delay
as computation time. Raw input at t cannot change commands through t, so its
earliest affected physical output is t+1+L. Such an implementation would need
timestamp-ordered processing, a validated command prefix, cancellable speculative
suffixes and atomic publication before the affected output latch.

For a FIFO planner with job arrival t_j and full cost C_j, a necessary deadline
check under this execution contract is:

```text
F_j = max(t_j, F_(j-1)) + C_j
F_j <= t_j + 1 + L
```

Use a guard cycle if publication follows the output latch. Include output
calendar work in C_j or give it separate deadlines. Arrivals include feedback
edges. Persistent overload defeats every finite L. Changing L changes the bus
trace, so each candidate delay must be validated again. This planner has not
been implemented; the Python callback is instantaneous in modeled time.

The next implementation comparison must include the full region engine,
context memory, programmable callback, I/O path and explicit capacity failure.
Compare with indexed firmware and a small bank of ordinary engines at equal
physical timing and supported behavior. Reject the ASIC direction if scheduling
overhead removes the saving or the application needs only a few fixed profiles.

## Reproduce

```sh
python3 -m unittest discover -s experiments -p 'test_causal_frontier.py'
python3 -m unittest discover -s experiments -p 'test_general_call_witness.py'
python3 experiments/measure_frontier.py --output experiments/frontier_results.json
python3 experiments/general_call_witness.py
```
