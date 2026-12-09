# Formal checks of ownership and output release

The [current-hardware follow-up](formal-current-hardware.md) reruns these
properties on the adopted accumulator core and adds a byte-operation watchdog
check. This page retains the original experiment and its historical scope.

**Source scope:** this report retains the frozen 20 MHz circuit's proofs.
The core STOP, watchdog and later release-transition checks apply to that
core, not the adopted accumulator core. The ownership proof has a separate
scope: it retains the top and loader while replacing core outputs with
arbitrary values. Those top and loader sources are unchanged in the current
build, but this does not extend the archived core proofs to the new ISA.
See the [current hardware contract](../../current-hardware.md) for its separate checks.

This supplement checks the unchanged Buscraft circuit at synchronous digital
state transitions. It does not change the frozen `39baefd` engineering release
or extend its physical qualification.

## Results

| Check | Result | Scope |
| --- | --- | --- |
| Ownership invariants | One joint temporal-induction proof passed; base cases checked at lengths 1 and 2, induction completed at length 2. | Unbounded within the sampled top/loader model, with arbitrary core outputs. |
| STOP and watchdog | Five SAT proofs passed. | One transition from every binary core state, under each property's stated precondition. |
| Routing examples | Six bounded model witnesses found. | Loader traffic, remaps, rejected conflicts, shared inputs and cross-engine handoff in the core-output abstraction. |
| Core examples | Six RTL simulations passed. | Actual core reset, program loading, STOP, expiry and repeated LIMIT reload. |
| Deliberately broken RTL copies | All six detected: two ownership defects and four core defects. | The same properties reject the declared defects; production RTL remains unchanged. |
| Saved-source execution | Both experiments repeated with matching source identities and outcomes. | Fresh solver/simulator execution using retained snapshots and already installed tools. |

The [result record](../../../results/formal_safety.json) binds the inputs, outputs and
evidence archive (`results/formal_safety_evidence.tar.gz`, not included). Earlier failed
harness attempts remain in that archive. The watchdog's earliest pre-plan
probes were edited in place and are diagnostic only; complete source snapshots
start with its first full run.

## What the checks add

The earlier eight [routing-cone SAT checks](../../../experiments/pin_routing/route_hazard_check.py)
assumed that a physical pin already had a stable, exclusive owner. The new
[ownership experiment](../../../experiments/formal_ownership/README.md) checks how the
actual loader and top-level circuit establish and preserve that ownership.
The separate [watchdog experiment](../../../experiments/formal_watchdog/README.md)
checks the core's release behavior at an individual clock transition.

Ownership is **one-hot-or-zero**: a pad may have no owner, but cannot have two.
The properties also require the registered owners to match the active route
descriptors, atomic commits, rejection of conflicting commits, and no output
contribution from input-only routes. Reset and disable are explicit exceptions
to the rule that active routes remain unchanged without a commit.

The ownership proof retains the actual top, both loaders, synchronized request
path and engine selection. It replaces core outputs with arbitrary values at
each formal step. This deliberately includes more status/data/direction
combinations than real cores can produce; it does not assume legal routes or
well-formed host traffic. The only initial environment requirement is a sampled
reset. Asynchronous reset handling is converted to a sampled digital model.

The core checks retain the actual core implementation. STOP must release its
directions without changing its output latch. When the core is running and
its armed watchdog reaches one, the next state must release directions and
fault, including during PAUSE or a wait. Reset, disable, CLEAR and STOP have
their documented higher priority. Releasing one engine does not require its
peer to stop driving separately owned pins.

## What a watchdog guarantee means

An individual formal step represents a clock edge, not elapsed wall time.
The watchdog requires a continuing clock. `LIMIT 0` disables it; executing
another LIMIT reloads it. The checks therefore do not assert that arbitrary
firmware must eventually time out. A host STOP request also traverses the
synchronized command path before the core receives STOP.

Neither these properties nor the existing simulations prove pad timing,
analog contention, metastability, power sequencing or silicon behavior.
The [physical bring-up review](physical-bringup-review.md) records those
separate checks and remaining measurements.

## How the proof setup is challenged

Bounded routing/loader-model witnesses exercise nondefault routes and rejected
conflicts. They establish reachability in the core-output abstraction, not by
actual firmware. In particular, the shared-input case deliberately combines
stopped status with all direction bits set to stress output masking.
Core examples start from reset, load instructions and observe active outputs
before STOP or timeout. Copies with deliberately broken RTL must fail the
same properties; the production RTL is never edited for these controls.
The monitor source must remain identical between a good and broken copy.

One early watchdog harness passed despite a broken STOP implementation: its
clocked assertion monitor had not become active within the checked interval.
The final harness stores the predecessor state, checks its successor and
requires the monitor to be active in every mutation counterexample. The
[qualification notes](../../../experiments/formal_watchdog/qualification.md) retain
that failure and its repair. This was a test-harness defect, not a chip repair.

These are established formal methods applied to specific safety properties.
They strengthen the evidence for this implementation; they do not constitute
a new verification method or prove arbitrary protocol firmware correct.

## Separate follow-up

The [follow-up experiment](../../../experiments/formal_followup/README.md) preserves
this archive and addresses two narrower questions. First, the same two ownership
defects now run through the original unconstrained induction assertion set,
with its 12-step induction ceiling. Both produce actual reset-reachable
base-case counterexamples; timeout or failure to converge would not count.

Second, extra loader assertions check PAUSE, argument staging and command gates.
A universal core-transition proof shows that a released, stopped core stays
released and stopped without START, even with stale RESUME or register-write
inputs. Together with the earlier STOP/expiry entry proofs, this supports
continued release until an explicit START. It is a compositional argument,
not an end-to-end temporal proof of the complete system. It also does not
reject an obsolete command arriving during a later, newly started PAUSE.
Argument staging means a valid byte is present, not that STOP has flushed it:
the unchanged loader retains that byte across STOP. The separate
[loader regression](../../../experiments/loader_contract/README.md) documents and
tests this contract; CLEAR or address selection invalidates the byte.

The [attempt history](../../../experiments/formal_followup/qualification.md) records
a narrower stale-register property after we inspected its mutation witness.
Attempt 02 already proved the unchanged core, but the broken-copy example
began stopped with an output direction still set. It showed stale register
changes without exercising released-state closure. Attempt 03 added
`directions == 0` to the stale-write precondition and required an actual
restart from a released state without START. The release-closure precondition
already required zero directions. The baseline still passed and the same
defect still failed; both attempts remain in the archive. No RTL changed.

Three baseline proofs and five mechanism-checked mutation controls pass;
saved-source replay reproduces their outcomes. The
[follow-up result](../../../results/formal_followup.json),
archive (`results/formal_followup_evidence.tar.gz`, not included) and
[restoration receipt](../../../results/formal_followup_verification.json) retain the
inputs and counterexamples separately. The [combined review](submission-review-followup.md)
connects these checks to the firmware, board-profile and clock experiments.

## Inspect or repeat

With Python 3, restore the archive and check its file identities and saved
solver outcomes:

```sh
python3 -B tools/formal_safety_evidence.py --output build/formal-safety-review
```

Use a new output directory. The [restoration receipt](../../../results/formal_safety_verification.json)
records this check; restoration itself does not execute a solver or simulator.

For fresh execution, follow the [ownership command](../../../experiments/formal_ownership/README.md)
and [watchdog command](../../../experiments/formal_watchdog/README.md). Supply Python 3,
Yosys with SAT and `chformal -lower` support, and Icarus Verilog for the core
witnesses. The recorded Yosys version is 0.69+75. Both runners record tool
identities and snapshot their inputs; tool binaries and dependencies are not
bundled. The saved-source replays reused this laptop's installed toolchain,
so they are not a fresh dependency installation or second-machine result.
