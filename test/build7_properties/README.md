# Two safety properties of the Buscraft RTL

Yosys proved both properties by temporal induction, with the normal reset
condition on the first clock edge. The [runner](run.py) inserts assertions
into temporary copies of the production modules. The repository sources
stay unchanged.

| Property | Claim after initialization | Deliberate fault detected |
|---|---|---|
| [Pad ownership](router.vh) | At most one of the 16 logical outputs can reserve each of eight pads, even while idle. | Ignoring the route conflict signal permits duplicate claims. |
| [Shared SRAM grants](slots.vh) | An inactive edge resets the schedule. After 512 consecutive active edges with grants suppressed, the next grant is engine 0, followed by 1, 2, 3 in rotation until inactive. | Shifting the grant mask from a base of 2 instead of 1 gives the wrong first grant. |

## Scope

The router proof includes the [top](../../src/flex_top_6.v), bank and
request logic, four actual [loaders](../../src/flex_loader.v), conflict
checks, and registered ownership masks. On the first edge reset is asserted.
Thereafter external inputs and engine status can vary arbitrarily. The
proof scans the masks for overlapping claims on every step. Removing the
cores and shared RAM leaves their signals unconstrained. This broadens the
inputs that the router must tolerate.

The [scheduler](../../src/shared_sram.v) proof starts inactive. An independent
countdown and rotating grant register predict the slot on every cycle,
including a restart during initialization. Inductive invariants relate
the countdown to the hardware's up-counter. The SRAM array is abstract.
No request, address or traffic assumption drives the schedule.

These are clock-edge safety properties. They cover neither analog reset or
pad transients nor memory contents, CPU instruction semantics, transaction
completion or firmware-level mutual exclusion. RTL-to-gates equivalence
is a [separate check](../../docs/current-release.md). A valid grant sequence
can still lose an early transfer in the [mailbox test](../../examples/build7/mailbox/README.md).

## Reproduce

Use Python 3.11+ and Yosys with SAT support (tested on 0.69+75). Run at the
repository root with a fresh output path.

```sh
python3 -B test/build7_properties/run.py --out build/properties
cmp build/properties/summary.json test/build7_properties/results.json
```

[Results and source hashes](results.json) cover two proofs and two controls.
Each case retains its generated design, Yosys script and log in the output
directory. Each control also retains a counterexample in `failure.vcd`.
The controls use bounded searches of 18 steps for the router and 514 steps
for the scheduler. Only the scheduler control forces continuous activity
after the initial reset. The induction proofs have no trace-length limit.
