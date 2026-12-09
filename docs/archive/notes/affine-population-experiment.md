# Constraint-defined device populations

September 19, 2026. This is a tested software candidate, not a selected ASIC
architecture. The experiment establishes compact, exact discovery responses
within an affine model. It does not establish a new algorithm, hardware savings,
additional driver-test coverage, or a probability of competition selection.

## Proposed capability

Describe a population of device IDs using binary equations instead of a list.
For 1-Wire, include the family byte, correlations between serial-number bits,
and the Dallas CRC. During SEARCH ROM, report whether the surviving population
contains a zero, a one, both, or neither at the next position. Consume the
controller's actual choice and continue with the matching subset.

The [official search specification](https://www.analog.com/en/resources/app-notes/1wire-search-algorithm.html)
defines this interactive branch protocol. The proposed compiler supplies the
population oracle; reset, presence, read/write slots, electrical behavior and
device functions are separate work. This is not a complete sensor emulator.

## Mechanism and stronger alternatives

The first implementation compiles `A*x = b` over GF(2). Eliminate variables in
reverse wire order. Each bit either leaves a free choice or closes one equation,
which forces that bit. Runtime state is the remaining equation residual, the
position and an alive flag. Consuming a one XORs a compiled column into the
residual. An inconsistent choice empties the population until a fresh start.

An independently compiled generator is simpler for the tested populations.
Represent IDs as a seed XOR a combination of basis words. Reduce the basis by
first set bit. At a pivot both choices exist; the chosen branch may XOR its
basis word into the candidate ID. At other positions the candidate supplies the
only available bit. Ordinary scalar firmware can execute this representation.
It can also prepare the alternative candidate during the two read slots, before
the controller sends its choice.

A transposed version retains only the chosen free coefficients and computes
each bit with a masked parity. Factoring the fixed family and ordinary CRC out
of the general relation saves more storage for this fixture. These are serious
baselines, not proposed new algebra.

## Reproduced evidence

Run `python3 experiments/affine_population.py` from the repository root.
The [experiment](../../../experiments/affine_population.py) writes
[machine-readable results](../../../results/affine_population.json).

- All 1,360 ordered pairs of equations for one through four variables pass
  36,080 exhaustive prefix checks. Another 100 eight-variable systems pass
  51,100 exhaustive prefix checks. Together they include 198 empty systems.
- A correlated 256-ID family passes 8,055 prefix checks against explicit IDs:
  every viable prefix and first-invalid branch. Dead suffixes are absorbing.
- Flipping each of the eight original CRC output equations separately produces
  exactly the expected altered ID set while preserving the other equations.
- A family containing `2^24` IDs passes 1,003 complete path checks. This is
  sampled validation, not enumeration or exhaustive validation of that family.
- The independently compiled generator agrees throughout. Its coefficient form
  also agrees on the large-family samples.

Storage below includes representation data, initialization, headers and runtime
state. It excludes the processor, memory access circuitry, physical interface
and host link. These are bit counts, not synthesis measurements.

| IDs | Residual representation | Ordinary generator |
| ---: | ---: | ---: |
| 32 | 4,301 bits | 538 bits |
| 256 | 4,103 bits | 731 bits |
| 1,024 | 3,971 bits | 859 bits |
| 16,777,216 | 3,047 bits | 1,756 bits |

The large coefficient-form baseline needs 1,716 bits. Optional alternative
buffers and target-equation tables are accounted for separately in the result.
Compression against an explicit list is real; it does not favor the first
proposed circuit over ordinary firmware.

## Prior art and remaining claim

[RFID blocker tags](https://home.iitk.ac.in/~chebrolu/sensor/rfid-blocker.pdf)
already simulate exponentially many identities during interactive tree walking,
including selected subsets. Thus implicit populations and live branch responses
are not new in themselves. The residual update is established
[syndrome-trellis algebra](https://lucris.lub.lu.se/ws/files/5319600/1157446.pdf).
[OneWireHub](https://github.com/orgua/OneWireHub/blob/main/src/OneWireHub.cpp)
already compiles explicit 1-Wire IDs into a compact decision tree.

The bounded search found no exact description of this affine, CRC-constrained
1-Wire population compiler. That leaves a possible application specialization,
not evidence of a first invention. Its usefulness must justify the additional
machinery over small explicit fixtures or masks plus an ordinary CRC generator.

## Limits and decision

A single affine population has power-of-two cardinality, and its discrepancy
positions are the same on every viable path. Earlier choices change forced
values, not which positions branch. Arbitrary uneven trees, individual device
removal, and independent writable sensor state need additional representations.
CRC-valid IDs cannot introduce a new discrepancy in the final eight CRC bits.

Large populations could exercise bounded enumeration and continuation, such as
[Linux's 1-Wire search](https://github.com/torvalds/linux/blob/master/drivers/w1/w1.c).
That workload has not been run here. Small explicit populations already cover
many search defects. No real driver bug or extra test coverage is claimed.

Retain this as a narrow software research candidate. Do not add a dedicated
relation engine to the ASIC on this evidence. The next useful gate is an
existing search implementation tested against identical explicit, generator and
relation oracles, with any failing population minimized. Continue this direction
only if it demonstrates useful coverage or practical resource savings beyond
the simpler fixtures.
