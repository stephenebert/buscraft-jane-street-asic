# What does one Buscraft instruction do?

I checked the frozen [engine](../../src/flex_core.v) and [loader](../../src/flex_loader.v)
against separately written next-state equations. Yosys found no difference for
any of the 65,536 instruction words or for any of the four loader reset routes.
This is a two-state, single-clock transition proof with symbolic memory
responses. It complements the [four-engine execution tests](../build7_reference/README.md).

I also changed one piece of the RTL at a time to ask which mistakes the tests
would catch. The distinction between internal state and visible behavior matters.

| Check | Result |
| --- | --- |
| Existing simulation fixtures | 224 of 298 edits detected |
| New public-pin tests, written after seeing the misses | 56 of the remaining 74 detected |
| Combined simulation | **280 of 298** detected |
| Internal transition checks on the original 74 misses | A counterexample for each of the 74 |
| Remaining 18 simulation misses | 16 masked loader differences and 2 reset differences that converge under the startup condition below |

The internal counterexamples overlap the simulation results. I count each edit
once in the simulation score. A counterexample from an arbitrary state need
not be reachable from reset. None of these planted errors is evidence of an
error in the production chip.

## One clock edge

[The reference equations](step.sv) implement the [ISA](../../docs/isa.md) using
a whitelist of complete encodings, a separate next-address calculation and a
linear CRC-16 transform. I had access to the RTL. The model takes the previous
register values, external inputs and memory responses directly. It does not
use the engine's decoder, ALU results or next-state signals.

[The checker](contract.vh) predicts the 112 core state bits, including both
input sampling stages, and all 512 program-valid bits. It also compares the
shared-data request, write, address and payload, diagnostic readback and the
instruction SRAM's enables, address, write data, bit mask and delay select.
It includes the speculative fetch address even when the instruction faults.
An unused address on the memory port need not correspond to a retired instruction.

[The runner](prove.py) instruments a temporary copy of the production core
with nine program address bits and shared data enabled, as in the final design.
The instruction memory supplies an arbitrary 16-bit word. A SAT query first
requires a witness that the core can decode a word in each high-nibble group.
A separate query asks whether the preceding edge's prediction disagrees with
the actual state or ports. Only the high nibble of the word is fixed in that
query. All initial state and inputs are free, including reset, invalid fetches,
stalls, simultaneous control requests and data grants. The first time point
supplies the state and the second checks the result of **one** edge.

[The loader equations](loader_contract.vh) cover 99 registered bits, command
pulses, write arguments, routing, selector output and deferred reads.
[The loader check](survivors.py) varies all inputs independently for each
of the four route defaults in [the top level](../../src/flex_top_6.v).
This boundary starts at the loader's request and nibble inputs.

Eight deliberately incorrect cores must yield witnesses. For example,
instruction `4B04` with the word register and the accumulator/receive pair
both equal to 1 should produce 2. Changing addition to XOR produces 0.
The other controls change the CRC polynomial, STOP during a store, edge
arming, upper-page resume address, word validity, illegal encodings and
diagnostic readback. These controls are separate from the 298-edit score.

The checks say nothing about analog sampling, clock timing, SRAM contents or
BIST. They do not prove the full chip, arbitration, request synchronizer,
pad ownership, protocol compliance or liveness. A shared mistake in the
contract and implementation can survive.

## How the simulations missed 74 edits

[The mutation generator](campaign.py) makes 130 edits to the core and 168 to
the loader. Each distinct copy inverts one selected condition (72) or flips
bit zero of one assignment (226). This deterministic selection covers
procedural guards, sequential updates and loader decoder assignments.
It is a sample of possible RTL mistakes. The [inventory](../../results/build7/isa_proof/campaign.json)
gives the source location, original expression, edit rule, modified file hash
and first observed mismatch for each copy.

The unmodified design must pass first. Each edit runs until its first failure
in the following order. The public-port quick test detected 157, the independent
execution trace detected 62, the boundary tests detected 3 and readback
detected 2. The execution subset used 16 generated programs in four groups
over 1,205 clocks with seed 712506. Compilation errors, crashes and timeouts
abort the campaign. A detection requires a fixture assertion or trace mismatch.

I then wrote [additional public-pin tests](supplement_tb.sv) for incomplete
frames, stale snapshots, route rollback, consumed staged bytes, sticky errors
and paused host writes. The [follow-up](../../results/build7/isa_proof/supplement.json)
records every outcome. I also compared the original 74 surviving edits
against the internal contracts, using the first default route for edited
loaders. Each modified transition differed in at least one state.

## Why 18 escaped simulation

[The paired checks](projection.py) drive the original and edited modules with
identical inputs. For each of the 16 loaders they prove that reset establishes
equal projected state, one arbitrary edge preserves this relation, and equal
projected states give equal consequential outputs. All four route defaults
are included. [The projection](visible_loader.vh) ignores invalid data only
under its validity conditions, including the following cases.

| Loader edits | Value that may differ |
| --- | --- |
| 035, 040, 125, 127 | Partial frame byte or upper-half flag with no low half |
| 070, 129 | Low byte with no staged operand |
| 059, 065, 073, 075, 089, 132, 134 | Invalid receive snapshot or its half selector |
| 136, 138, 139 | Absent diagnostic data, validity or saved status |

Pending diagnostic reads retain their status. Write arguments are compared
when consumed. The control strobes, program address and readback always
match. For core edits 002 and 003 a sampled reset is followed by two clocks
with reset released and START low. Only the sampling registers may differ
after reset and after the first sample. All state and compared ports agree
after the second sample. The proof assumes common external inputs, including
memory responses. It makes no promise for an earlier launch.

Three already detected edits challenge these checks. Loader 126 must violate
reset agreement, loader 088 must violate one-step preservation and core 004
must break convergence. All three produced counterexamples.

## Reproduce

Run from the repository root with Python 3.11 or newer. The offline check
reconstructs the mutation inventory, CRC columns and reference vectors,
checks source and receipt hashes, and validates the recorded outcomes.

```sh
python3 -B test/build7_isa_proof/check.py
```

To rerun the proofs and simulations, put Yosys, Icarus Verilog and vvp on
the path and choose an unused work directory. The recorded run used Python
3.13.5, Yosys 0.69+75 (f0b945f63) and Icarus 14.0 (5591c2dde).
The script uses up to three workers and needs no network access.

```sh
sh test/build7_isa_proof/run.sh /tmp/buscraft-proof
diff -ru results/build7/isa_proof /tmp/buscraft-proof/evidence
```

The work directory retains solver scripts, logs and counterexample VCDs.
The compact receipts cover the [core](../../results/build7/isa_proof/proof.json),
[loader and internal differences](../../results/build7/isa_proof/survivors.json)
and [paired checks](../../results/build7/isa_proof/projection.json). The
reference inventory and first-failure messages can depend on tool versions.
