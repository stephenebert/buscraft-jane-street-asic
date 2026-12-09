# A useful next increment: choose the protocol pins

The separate pin-routing prototype passes its digital checks, fresh placement
and routing, extracted timing and routed-gate replay. It keeps both 128-word
engines and the existing four-logical-pin instruction set. Each logical pin
can now select any physical UIO pin, and
both engines can observe the same wire. Output permissions reserve each pad
for at most one logical driver. The verified `b352ee5` submission remains
unchanged. All nine official prechecks pass; the prototype is not promoted.

## What became possible

The same generated UART transmitter and receiver programs communicate through
one physical pin, first UIO6 and then UIO2. No external loopback connection or
firmware change is needed. The receiver reports `0xa5`, and a separate decoder
recovers that value from the public pin trace in both runs. This is digital
simulation of the real instruction engines and host loader, not measured board
operation. It demonstrates the routing mechanism; a shared I2C responder and
monitor remains a prospective application requiring its own test.

The host changes a stopped engine's complete configuration atomically and
reads it back. PAUSE is not stopped. A conflicting request preserves active
routes, and the other engine can continue executing. Input-only permissions
mask every firmware output request without raising an execution fault; users
must give programs the output permissions their protocols require.

Instruction headroom is unchanged: the 64-word trigger leaves 64 words in
its engine, and the 101-word diagnostic UART leaves 27 in the other. Dropping
that UART frees its entire engine. These are separate memories, not a shared
pool. There are still eight physical pins, four logical pins per engine, no
FIFO/DMA and no direct inter-engine event channel.

## The review caught something cycle simulation missed

The first version passed its digital cases but selected outputs directly from
binary route registers with a priority mux. During a stopped engine's change
from physical pin 3 (`011`) to pin 4 (`100`), different propagation delays could
momentarily select pin 0 (`000`). That transient could suppress a running
peer's output. Both intended endpoint configurations could be valid, so
checking only the clocked endpoints was insufficient.

The repair registers 64 one-hot output-ownership bits alongside the accepted
configuration, then combines each pad's owned data and enables with OR logic.
For a pad reserved by the peer, the stopped engine's ownership bits stay zero
before and after its commit. Binary route selectors now feed only input
selection and readback, not output selection. Instruction timing is unchanged.

The original RTL is retained as a negative control. An explanatory propagation
model reproduces its counterexample. Eight SAT checks on the extracted output
logic establish independence from unrelated inputs, assuming a stable one-hot
ownership column for the observed pad. A connectivity check confirms that each
output uses only its ownership column and data/direction signals. This is a
focused structural and combinational argument, not an analog glitch proof,
SDF timing simulation or an exhaustive proof of the loader's sequential state.

## Measured results

| Check | Result and scope |
| --- | --- |
| Public-port acceptance | 151 directed cases, 1,758 assertions; all 64 input mappings and 64 output mappings at both levels. |
| Shared-pin demonstration | Unchanged TX/RX firmware, independently decoded `0xa5` on UIO6 and UIO2. |
| Configuration lifecycle | Conflicts, partial updates, consumed arguments, running/paused rejection, STOP/CLEAR, disable and stopped-clock reset checked. |
| Peer activity | 5,000 equal public data/OE cycles during accepted/rejected route changes; a separate host test checks another 2,048-cycle schedule. |
| Prior compatibility | 32 cases and 11,610 assertions pass, including the 16,000-cycle UART/peer test. The copied fixture moves its invalid selector test from 2 to 6 because selectors 2–5 intentionally become route readback. Old legal commands are preserved. |
| Fault sensitivity | Separate copied candidates with output validation or ownership masking disabled are rejected by behavioral checks. |
| Output logic | Original propagation counterexample retained; eight conditional SAT checks and output dependency audit pass. |
| Same-library synthesis | 18,298 cells / 412,124.1768 library-area units versus 16,560 / 394,519.3182 for the complete baseline: **4.46% more mapped area**, below the predeclared 10% ceiling. |
| Fresh physical flow | Same 6×4 footprint and 20 MHz target; 28 acceptance checks pass across three timing corners and the aggregate physical metrics. |
| Routed cost | 580,339 µm² standard-cell area, **3.62%** above the baseline; 64.31% core utilization. |
| Routed replay | 151 routing cases plus 32 compatibility cases pass; recorded traces match RTL. Functional replay without SDF. |
| Official layout precheck | All nine unmodified checks pass, including the full CMOS5L KLayout DRC rule deck. |

The original binary-routing prototype's 3.35% increase is retained as an earlier
result. It is not the resource figure for the repaired design. The fresh physical
run separately establishes fit and timing under its recorded constraints; see
the [physical review](../reviews/pin-routing-physical-review.md) for margins and scope.

## Evidence and next decision

The [experiment guide](../../../experiments/pin_routing/README.md) and
[predeclared plan](../../../experiments/pin_routing/plan.md) give the interface and
reproduction commands. The original run saved the following receipts in
`results/pin_routing_evidence/`. Of the eleven receipts below, this checkout
includes the two linked files. The [summary of all checks](../../../results/pin_routing_prototype.json)
records the outcomes of the other nine.

- Functional checks (`functional.json`)
- Compatibility and broken controls (`controls.json`)
- Python host integration (`host.json`)
- Output-logic investigation (`output_cone.json`)
- [Complete baseline/candidate mapping](../../../results/pin_routing_evidence/mapping.json)
- Physical-flow preparation (`physical_preparation.json`)
- Completed physical flow (`physical_completion.json`)
- [Final physical metrics](../../../results/pin_routing_evidence/physical_metrics.json)
- Routed functional replay (`routed.json`)
- Official layout precheck (`official_precheck.json`)
- Combined physical qualification (`physical_qualification.json`)

The summary binds the receipts to their original local runs and source hashes. Physical
preflight resolves the same 80-step flow with zero configuration changes;
only the candidate loader and top source bytes differ. It snapshots 186 inputs
and evidence files. That fresh-synthesis command has now completed with exit
code zero. Preparation receipts remain historical records; the separate
completion receipt records execution. A preceding container-entry preparation
error is retained; it executed no physical steps and was corrected before the
passing preflight.

Each run retains its own sources, raw evidence and tool identities. Earlier
versions remain separately identified. The production RTL, metadata, existing
physical run and verified release package were not edited.

Complete adapter/tool integration and release verification before adopting the
candidate. Placement, routing, extracted timing, routed replay and official
layout prechecks now pass for this exact candidate.
The current release remains the fallback. This is a concrete flexibility
improvement using established techniques, not a demonstrated debugging win or
a new general verification method.
