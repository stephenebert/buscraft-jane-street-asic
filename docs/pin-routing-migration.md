# Configurable pins: the Buscraft interface

> Historical two-engine design. For the four-engine 50 MHz submission, use the [instruction set](isa.md) and [loader tests](../experiments/build7/README.md).

Buscraft has two engines, 128 instruction words per engine and
four logical pins per engine. Each logical pin selects any of eight UIO inputs.
A writable descriptor reserves that physical output exclusively. The engines
can share inputs but cannot both drive the same wire. Routing adds flexibility
without changing the instruction set or the three-exchange host transport.

At the time of this test, the selected files matched the qualified routing
candidate. The frozen `experiments/pin_routing/rtl`
copies and [physical qualification](archive/reviews/pin-routing-physical-review.md) identify
that circuit. The fixed-bank `flex-v2` package at
`b352ee58c043d0c8842faf3f10698f24f0f1e8c2` remains historical evidence.

## Select the circuit and physical wires explicitly

| Property | `legacy-v1` | `flex-v2` | `flex-v3` |
| --- | --- | --- | --- |
| Engines × instructions | 1 × 64 | 2 × 128 | 2 × 128 |
| Local P0–P3 | UIO4–7 | Engine 0 UIO0–3; engine 1 UIO4–7 | Any UIO0–7, independently selected |
| Loader | UI byte and UIO0–3 | UI nibble and UO ACK | Same as `flex-v2` |
| Pico UIO output enables | `0x07` | `0x00` | `0x00` |
| Route declaration | Unsupported | Unsupported | Four physical indices and logical writable mask |

Reset maps engine 0 to UIO0–3 and engine 1 to UIO4–7, both with mask `15`.
Reservations persist while stopped. To move an output onto a peer's reserved
pin, explicitly stop that peer and configure its intended reduced permissions
first. Configuration never stops or resets the peer implicitly.

The [datasheet](info.md) gives every transport signal and route control. The
board adapters require `hardware_profile="flex-v3"`, `design_profile="flex-v3"`,
`engine`, `pin_mapping` and `writable_mask` before I/O. These are operator
assertions, not automatic chip detection. A readback proves the loaded
descriptor, not the external wiring or electrical compatibility.

For the trigger, logical P0 is SDA, P1 SCL, P2 the generated peripheral input
and P3 unused. A useful nondefault setup is:

```python
hardware_profile="flex-v3"
design_profile="flex-v3"
engine=0
pin_mapping=(2, 0, 5, 3)  # SDA=UIO2, SCL=UIO0, event=UIO5
writable_mask=4          # only logical P2 can drive
```

The board fixtures also exercise engine 1 with `(6, 4, 1, 7)`, mask `4`.
Both event outputs cross their old bank boundary. Before configuring the
selected engine, the stopped peer explicitly releases its default P1 reservation
by retaining its default map with mask `13`. Its other reservations remain.
The complete Linux matrix uses the first map; the race-window sweep uses the
second. They are separate runs, not two simultaneous Linux applications.

## Configure, load, then arm

Use one shared transport and serialize host operations. The manual loader,
continuous-clock loader and Linux bridge all support Buscraft:

1. Perform documented startup with all eight Pico UIO outputs released.
2. Explicitly establish peer reservations if needed. The selected engine must
   be stopped and healthy; PAUSE does not permit a route change.
3. Configure the four routes and check all four active readback nibbles.
4. CLEAR and load the program. START or ARM verifies the expected active routes.
5. Keep the clock running for execution, peer operation and watchdog expiry.

STOP and CLEAR retain active routing. STOP discards uncommitted shadow entries.
Reset or disable restores default maps. Physical deselection removes power:
throw away the transport and ARM receipt, repeat startup, reconfigure and reload.
Two input synchronizer edges follow a route change. Manual stepping advances
both engines and cannot preserve a peer's real-time waveform.

Copy `routing_host.py` with `flex_host.py` and the selected
[board adapter](../demo/asic-bringup/README.md). The
[continuous controller](../demo/asic-bringup/CONTINUOUS.md) and
[Linux bridge](../experiments/linux_host_bridge/README.md) explain ownership and
ARM receipts. SDK-shaped tests run those adapters against RTL public pins;
no actual demo board or GPIO voltage is simulated by that API contract.

## Programs, timing and reviewer demo

Select `flex-v3` in generators; omitting the profile retains legacy behavior.
The 128-word ISA is the same as `flex-v2`. Timing contracts additionally require
explicit `pin_mapping` and `writable_mask`. The independent replay drives and
observes physical UIO pins and rejects output enables outside those permissions.
The general route API accepts input-only aliases; the current SPI/UART and
recipe timing fixtures require distinct physical wires.

```sh
./demo/submission/routing.sh --fresh-runtime \
  --output build/routing-review-new

python3 -B tools/qualify_trigger.py --hardware-profile flex-v3 --engine 1 \
  --pin-mapping 2,5,0,7 --writable-mask 4 \
  --recipe experiments/recipe_preflight/example.json \
  --output build/routing-recipe-new
```

Run the release command from frozen baseline `39baefd`, as specified in its
[release guide](../demo/submission/ROUTING-README.md). For the recipe command,
first use the [qualified recipe checkout](../experiments/recipe_preflight/README.md#run-it).
These source-pinned experiments are not current-tree regression commands.

The eight-chapter [reviewer](archive/reviews/routing-reviewer.md) retains 1,920 recipe
executions, both failing firmware controls, extended-address tests, routed
SPI/UART timing, ownership mutations and peer isolation. Recipe chapters use
nondefault maps and run separately. The compiler still emits the repaired
64-word trigger; 128-word hardware capacity is not padding in that result.
The [OCaml client](../demo/ocaml-trigger/README.md) forwards the same route
identity to the checker and adds no chip logic.

## Errors caught during migration

The first Linux routing tests rearranged pins within their old banks. Review
found that the fixture still enforced a fixed-bank output mask. We replaced
that check with the declared physical ownership mask and reran the Linux and
race matrices with event outputs across the bank boundary. A regression also
rejects an unowned output that the old bank check would have allowed.

A separate review found that the continuous trigger controller could arm an
input-only P2 route and mistake a peer-owned signal for its own event. ARM now
requires permission to drive logical P2 before any hardware I/O. Tests retain
that peer-signal counterexample and a valid cross-bank event. Generic input-only
routes remain supported by the ordinary loader. Neither repair changes the
qualified RTL.

## Evidence and its limits

New routing evidence has its own profile, source identities and raw observations.
The original `legacy-v1` and fixed-bank receipts are retained unchanged.
The [board and Linux migration record](../results/pin_routing_board_migration/manifest.json)
records the original evidence hashes. The full board-migration archive stays
with the frozen engineering checkout. Use that checkout for the re-audit below.

Use a separate checkout of the frozen engineering revision
`39baefd6d366a2acd9d109141b951e8599530738` for the migration commands below.
They require the adapter and fixture hashes captured at that checkpoint.
Later API and error-handling repairs do not replace these historical inputs.
For the workloads rerun on the submitted 50 MHz design, follow the
[historical replay instructions](historical-replays.md#check-the-recordings).

```sh
python3 -B tools/check_routing_board_migration.py
python3 -B tools/check_routing_submission.py
python3 -B tools/check_routing_ocaml.py
```

The [OCaml packet](../results/pin_routing_ocaml/README.md) retains its actual
compiled client, raw histories, rejected controls and source snapshots.
Those commands inspect retained results. They do not launch new Linux boots,
rebuild the kernel, or rerun physical implementation. The release reviewer and
RTL/gate checks have separate executed receipts; the
[package instructions](../demo/submission/ROUTING-README.md) describe exact-source
reproduction and restoration.

Linux uses the real pinned kernel, driver and interrupt path under QEMU with a
virtual peripheral/chip fixture. The retained binaries are identified rather
than represented as a fresh kernel build. The fresh cross-bank race sweep passes its original console auditor with no
normalization. An earlier within-bank attempt retains its console-audit failure
and narrowly recognized boot-log suffix adaptation as historical evidence;
it is not counted in the new coverage. Raw output remains unchanged. These
tests do not establish real-time QEMU-to-board latency or electrical interoperability.

Placement, routing, extracted static timing and official prechecks passed for
the promoted circuit. Functional netlist replay is without SDF. The final
carrier identity, characterized pad limits, assembled board and manufactured
chip still require physical qualification. Routing does not remove those limits.
