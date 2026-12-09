# Give either engine access to any protocol pin

This is a separate flexibility prototype based on verified release `b352ee5`.
It does not replace the selected submission or inherit its physical results.
The repository remains private.

Each of the two engines still has four logical pins and 128 instruction words.
The new routing configuration connects each logical pin to any of the eight
physical UIO pins. Firmware can keep its existing logical pin numbers. Both
engines can observe the same wire, but only one logical output may own it.

For example, a UART transmitter and receiver can use the same physical pin
without an external loopback jumper. The receiver can have all output
permissions disabled. Even firmware that sets every direction bit cannot
drive through those input-only routes. A prospective application is a bus
responder and a separate transaction monitor sharing their input wires; that
application requires its own protocol test and is not established by UART.

## Capacity and limits

| Resource | Verified release | Routing prototype |
| --- | --- | --- |
| Engines | 2 | 2 |
| Instruction storage | 128 words each | 128 words each |
| Logical pins per engine | 4 | 4 |
| Physical pin choice | Fixed bank of four | Any of the eight UIO pins |
| Same input observed by both engines | Needs external wiring between banks | Select the same physical pin |
| Output ownership | Fixed bank | Explicit exclusive reservations |
| Trigger plus diagnostic UART spare words | 64 and 27 | Unchanged by routing logic |

This adds neither physical pins nor FIFOs, DMA, a shared instruction store or a
direct event channel between cores. Ownership is reserved even while a program
is idle; this is not arbitration between simultaneous output drivers. Routing
is established architecture, not a new verification algorithm or evidence of
better debugging than every alternative.

## Configure a stopped engine

`host.py` extends the existing flex transport. Its `Link` uses the same three
write/read/advance callbacks as `experiments.flexibility.host.Link`. It must be
used with this candidate RTL; the released chip does not implement these route
commands and cannot be identified automatically by this API.

```python
from experiments.pin_routing.host import Link

link = Link(write_ui, read_uo, advance)
tx, rx = link.engine(0), link.engine(1)
tx.stop()
rx.stop()

# First release engine 1's default output reservations. Both logical pin 0s
# then observe UIO6, and only engine 0 may drive it.
rx.configure_pins((6, 1, 2, 3), writable_mask=0)
tx.configure_pins((6, 1, 2, 3), writable_mask=1)
```

The helper validates the full request before writing, requires the selected
engine already stopped, stages four entries, commits atomically and checks
readback. It never stops or resets the peer. PAUSE is still running and cannot
be remapped. Conflicts preserve the active configuration; explicitly STOP the
selected engine to clear its error before retrying. Program STOP/CLEAR preserve
active routes and discard unfinished shadow changes. Global reset or disable
restores default routes; physical deselection/power loss requires startup and
complete reload, including any non-default routing.

Input selection precedes each core's existing two-stage synchronizer. Allow at
least two core edges for a changed route to settle; normal configuration,
readback and START exchanges provide more. Digital input sharing does not
guarantee identical metastability resolution in manufactured hardware.

The output mask is a deliberate capability restriction, not an execution
fault. Programs that require output drive must be paired with the corresponding
permissions. Readback verifies the descriptor, not external wiring.

## Reproduce the experiment

Use installed local Icarus and the native OSS CAD Suite. These commands create
new evidence directories and refuse to overwrite an existing run:

```sh
python3 -B experiments/pin_routing/run.py --output build/routing-check \
  --iverilog /path/to/iverilog --vvp /path/to/vvp
python3 -B experiments/pin_routing/host_check.py --output build/routing-host \
  --iverilog /path/to/iverilog --vvp /path/to/vvp
python3 -B experiments/pin_routing/check.py --output build/routing-controls \
  --iverilog /path/to/iverilog --vvp /path/to/vvp
python3 -B experiments/pin_routing/map.py --output build/routing-area \
  --tools /path/to/oss-cad-suite --pdk /path/to/pdk
```

The [predeclared plan](plan.md) specifies the behavior and rejection gates.
Source snapshots, raw observations, tool identities and failed controls are
retained alongside each report. Physical qualification status is recorded
below. Tool/board integration and release verification are also required before
this prototype can replace the current submission.

The [prototype review](../../docs/archive/notes/pin-routing-review.md) records the
151-case acceptance result, prior compatibility, 4.46% mapped-area increase and
the output-routing risk found and repaired during independent review. Reproduce
the focused output-logic check, including its retained original counterexample:

```sh
python3 -B experiments/pin_routing/route_hazard_check.py \
  --output build/routing-output-check --tools /path/to/oss-cad-suite
```

The checker uses the deliberately flawed original top in `controls/`; never
include that file in the candidate's normal compile. Current candidate sources
are only `src/flex_core.v` and `experiments/pin_routing/rtl/*.v`.

## Physical qualification

The [physical review](../../docs/archive/reviews/pin-routing-physical-review.md) records the
fresh run and its exact scope. Placement, routing, all three extracted timing
corners and 183 routed replay cases pass. All nine official prechecks also
pass, and the combined evidence audit passes; the verified submission remains
unchanged.

These commands use the pinned local CMOS5L assets and the preserved qualified
`build/flexibility-physical-05` baseline. They require restoring those assets;
they are not a dependency installer for an empty checkout. Docker runs locally
with networking disabled. No GitHub Actions or remote machine is used.

After producing the five digital/resource results above, prepare a new run:

```sh
python3 -B experiments/pin_routing/physical.py \
  --assets /path/to/asset-root \
  --qualified build/flexibility-physical-05 \
  --mapping build/routing-area/result.json \
  --host-check build/routing-host/report.json \
  --public-check build/routing-check/report.json \
  --controls build/routing-controls/report.json \
  --hazard-check build/routing-output-check/report.json \
  --output build/routing-physical
python3 -B experiments/pin_routing/execute.py \
  --physical-root build/routing-physical
```

The second command starts fresh synthesis, placement and routing and records
the actual container exit. If monitoring is interrupted, the container keeps
running; resume collection with the same command plus `--collect`. A completed
attempt is never overwritten. Preparation records remain historical records of
the inputs; `completion.json` records what subsequently ran.
This convenience launcher was added after the successful manual launch; its
collection checks are tested, but its launch path has not completed a full
physical-flow trial.

After a successful flow exit, check all three extracted timing corners, run
the unmodified official layout precheck, and replay both the routing and prior
default-route fixtures against the final netlist:

```sh
python3 tools/check_physical_reports.py build/routing-physical/runs/candidate
python3 -B experiments/pin_routing/precheck.py \
  --assets /path/to/asset-root --physical-run build/routing-physical \
  --output build/routing-precheck
python3 -B experiments/pin_routing/precheck.py \
  --output build/routing-precheck --execute
python3 -B experiments/pin_routing/routed.py \
  --physical-run build/routing-physical/runs/candidate \
  --rtl-result build/routing-check \
  --pdk-root /path/to/asset-root/build/physical-closure-tools/pdk \
  --compatibility-controls build/routing-controls \
  --iverilog /path/to/iverilog --vvp /path/to/vvp \
  --output build/routing-routed
python3 -B experiments/pin_routing/qualify.py \
  --physical-root build/routing-physical --precheck build/routing-precheck \
  --routed build/routing-routed --output build/routing-qualification
```

`qualify.py` also checks the final flow state, raw timing reports, evidence
hashes, post-run resolved input files and agreement between the tested netlist
and layout exports. A pass
qualifies this block under the recorded models and constraints. It does not
establish board timing, analog pin behavior, manufactured-silicon operation or
exhaustive equivalence. Gate replay is functional, without SDF annotation.
