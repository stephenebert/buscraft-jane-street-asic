# One digital transition of the four-engine chip

I compared the final 50 MHz RTL with separately written next-state and
wiring equations. Yosys found no difference in 22 SAT queries. This is a
**compositional proof**. I checked modules for all input values and checked
the actual connections between them. The proof uses all 3,044 digital
register bits outside the five SRAM macros. It covers one edge in two-state
logic. I had access to the implementation when writing the reference.

| Boundary | State bits on chip | What the solver checked | Mismatch queries |
|---|---:|---|---:|
| Four engines | 2,496 | One shared implementation, 112 bits of execution state and 512 validity bits per engine. All 65,536 instruction encodings, fetch pins, readback and shared requests. | 16 |
| Four loaders | 396 | All 99 bits per loader, status, commands and ports with each of the four reset routes. | 4 |
| Shared SRAM controller | 10 | Initialization, four rotating slots, masked and enabled memory commands, addresses, data and read return. | 1 |
| Top level | 142 | Reset release, pad permission, synchronized request, acknowledgment, bank, host bundle, four ownership maps and routing. | 1 |

## Why the boundaries compose

The [hierarchy check](blocks.py) elaborates the production sources and counts
the actual registers and instances. It verifies rising-edge clock connections
and all five SRAM clock and disabled BIST connections. A flattened Yosys
structural check also tests for undriven signals, conflicting drivers and
combinational loops.

The [top-level comparison](chip.py) first checks the actual parameters
and port widths. It replaces each child output with an unconstrained signal
and makes every child input observable. The 757 input bits comprise 19
external inputs, 142 current state bits and 596 arbitrary child output bits.
The 713 comparisons comprise 24 external outputs, 534 child inputs, 142
next-state bits, 11 clock pins and two asynchronous reset controls. The
reference expresses route conflicts as pairwise comparisons and computes
the pad muxes, status and bank behavior separately. It also checks the
flip-flop types, reset polarity and reset values.

The [engine](../build7_isa_proof/step.sv) and
[loader](../build7_isa_proof/loader_contract.vh) contracts were rerun with
unconstrained inputs for those exact profiles. Their registered outputs
are part of the compared state. Their combinational outputs are compared
at the edge. The [memory contract](memory.vh) treats initialization and
round-robin service as positions 0 through 1023, returning to 512 after
1023. The synchronous memory outputs are five arbitrary 16-bit values
shared between implementation and reference. Equal commands to equal
memories would preserve their relation. That statement assumes the macros
behave alike and does not prove their internal behavior.

Since the wiring check holds for arbitrary child outputs, it holds in
particular when the verified children supply those outputs. Since each
child comparison holds for arbitrary inputs, it also holds for those
particular connections. The result concerns the current outputs and
successor state for the same starting state, inputs and memory responses.
It is a collection of local equivalences with checked bindings.

## Controls and scope

The solver found 40 witnesses, one per instruction group, 14 shared-port
situations and 10 top-level conditions. These demonstrate satisfiable
queries. They do not show reachability from reset. Changing eight engine
behaviors, two loader behaviors, six memory-controller behaviors and 16
top-level connections in disposable copies gave 32 counterexamples. This
small test of the proof is separate from the previous mutation campaign.

The proof does not establish analog reset behavior, metastability, memory
yield, propagation timing, liveness, protocol correctness or that the
reference itself is free of mistakes. It makes no claim of a monolithic
gate-to-spec proof. The [two induction checks](../build7_properties/README.md)
and the routed gate simulations answer separate questions.

## Replay

From the checkout root, the first command checks the [receipt](../../results/build7/whole/proof.json)
and source hashes. The second invokes Yosys on new temporary copies and keeps
its logs, generated comparisons, counterexamples and a new proof.json.
Python 3.11 or newer is sufficient for the first command.

~~~sh
python3 -B test/build7_whole/run.py
python3 -B test/build7_whole/run.py --out build/fresh-whole-check
~~~
