# Board API to actual RTL loader check

**Current selected hardware: Buscraft, with explicit pin routing and output permissions.**
See the [current migration guide](../../docs/pin-routing-migration.md) and the current-profile instructions below
before wiring or loading. Earlier `legacy-v1` and fixed-bank `flex-v2` examples
are retained compatibility workflows; their pin assumptions do not declare a
Buscraft route. Always select the actual hardware profile explicitly.


Run locally in the existing simulation runtime:

```sh
python3 -m experiments.asic_board_loader.prepare_sdk --output build/asic-board-loader-sdk
python3 -m experiments.asic_board_loader.test_source_contract build/asic-board-loader-sdk \
  --output build/asic-board-loader-sdk/source-contract.json
docker run --rm --network none -v "$PWD:/work" -w /work \
  protocol-linux-integration:20261004 \
  python3 -m experiments.asic_board_loader.run \
  --output build/asic-board-loader-fresh
python3 -m experiments.asic_board_loader.audit build/asic-board-loader-fresh
```

`run.py` refuses to overwrite an output directory and retains the executed
Python, Verilog and startup sources, SHA-256 bindings, simulator log, raw public
pin trace, full RPC transcript, result checkpoints and execution receipt.
The executed runtime image is
`sha256:1c39bf6279c1a3286f7fa1552d69fa9c638bcf142a75f23a761fc5e750fcdb02`.
A cached runtime is used; this is not a fresh-dependency build.

`client.py` imports the actual `demo/asic-bringup/loader.py` and unchanged
`demo/asic-startup/startup.py`. The synchronous helpers run in a separate Python
process. `facade.py` transports each SDK-shaped operation over a local socket.
`bench.py` executes it against the unchanged public-pin production RTL in
Icarus/cocotb. ACKs, status and protocol output values come from the actual RTL,
not a fake that acknowledges every call. Software selection models the pinned
SDK's release of every Pico UIO driver; startup must restore only mask `0x07`.
Per-pin direction and pull operations are recorded and checked. Actual pinned microcotb `LogicArray` values cross the facade,
so the loader must convert each sampled byte to `int` before bit shifts.
This tests the SDK value representation without importing the hardware SDK.

Cases cover a full 64-word image driving P2 HIGH, replacement by a 3-word image
driving P2 LOW, STOP releasing protocol directions, stopped-clock reset and
fresh startup/reload, five invalid-image forms rejected before I/O, and a short
image falling into an invalid trailing instruction. Deliberate stale ACK
readback must time out after 16 post-request clocks. A reported illegal Pico
output-enable mask must be rejected before executing a new command. Both
faults must enter reset, park the clock LOW and release Pico drive. The illegal
mask is a corrupted API readback control; the test does not actually short
physical outputs or claim to detect external electrical contention.

`audit.py` separately reconstructs acknowledged commands and loaded images
from public pins, checks output evidence and nonoverlapping modeled directions,
verifies retained source identities and checks the bounded ACK failure path.
It imports neither the loader nor the SDK facade. The 64-word and replacement
images are checked exactly from wire commands. Simulator-internal instruction
memory is never read.

The retained attempts show why passing a permissive API model is insufficient:

- Runs 01 and 02 passed RTL tests but used stale SDK docstring names `uio_inN`.
  Actual `gpio_map_base.py` defines `uioN`; review caught and corrected this.
- Runs 03 and 04 used corrected pin names. Run 04 added selected-design identity
  checking, but the facade still returned plain integers.
- Following the SDK's pinned microcotb submodule exposed that `IO.value` is a
  `LogicArray` without right-shift support. The loader now calls `int()` before
  shifting or testing status. Run 05 passed using the actual pinned type.
- Run 06 is the final exact-source run with freshly downloaded and hash-verified
  SDK/microcotb source, the microcotb LGPL-2.1 license retained alongside snapshots
  (with individual BSD-3-Clause notices on cocotb-derived type files),
  and the same previously cached simulator image.

All initial attempts remain available; their pass status does not establish
real SDK compatibility. Run 06 is preserved legacy evidence. Its independent audit
reconstructs 161 acknowledged commands and image lengths 64, 3, 3 and 1 from
1,899 public-pin records. Four deliberate copied-evidence corruptions are
rejected. Three invalid constructor declarations are refused before I/O, and
importing the helpers does not initialize hardware. Full SDK and physical
board execution are still not performed.

Limits: the facade is an API-contract model, not the full SDK or RP2040/RP2350 CPU; its byte-value type is actual pinned microcotb;
CPython ran the MicroPython-compatible source. Project selection is represented
by enable and its documented UIO-release side effect, not a whole shuttle
multiplexer scan. Millisecond waits advance virtual time without an automatic
clock. There are no analog pads, power ramps, cable delays, physical pull-ups,
unknown manufactured project IDs, target Linux board, or actual peripherals in
this loader experiment. It validates an isolated manual-clock bring-up path,
not real-time application performance or fabricated-silicon success.

## Configurable routing migration

`run.py --hardware-profile flex-v3 --engine 0` (or1) compiles `src/flex*.v` and
executes the actual portable adapter with cross-bank maps
P0/P1/P2/P3 = UIO2/0/5/3 for engine 0 and UIO6/4/1/7 for engine 1.
The logical P2 event crosses the old bank boundary. Each startup explicitly
configures the stopped peer on its default map with writable mask 13, releasing
its P1 reservation, then reads back all four entries before configuring the
selected map with mask 15. Peer output P0 remains available. The checks retain the 128-word load,
peer-preserving fault/timeout controls, and add declaration refusal before I/O,
running/PAUSE remap refusal, ownership-conflict recovery, input-only permissions,
STOP retention and reset defaults. The independent audit reconstructs route
commits and every active-entry readback from public pins. It requires the
peer release and its readbacks before the selected cross-bank commit, checks
every physical output against active writable ownership, and rejects a
corrupted route readback as well as the original four evidence controls. Run `audit.py` and
`test_audit.py` on the new output directory. Existing evidence is preserved.
