# Two-engine interface and migration guide

> Historical `flex-v2` release, qualified at `b352ee58c043d0c8842faf3f10698f24f0f1e8c2`.
> Statements about the current release below describe that snapshot.
> For the current circuit, see the [Buscraft architecture and ISA](isa.md).

The selected submission design is **`flex-v2`**: two independent 128-word
engines, with four fixed protocol pins per engine. The original chip is
preserved as **`legacy-v1`**.
These are incompatible physical interfaces. Select the profile explicitly;
software cannot identify the silicon automatically from this interface.

The selected RTL is copied unchanged from the local physical qualification in
[the flexibility evidence](../results/flexibility_prototype.json) into
`src/flex_core.v`, `src/flex_loader.v` and `src/flex_top.v`. `info.yaml` selects
`tt_um_stephen_ebert_flex`. The experiment copies and their original receipts
remain frozen. The release checks source identity and physical configuration;
copying the sources is not a new place-and-route run or a manufactured-chip test.

## Wiring and ownership

| Signal | `legacy-v1` | `flex-v2` |
| --- | --- | --- |
| Host data | UI 0–7, byte | UI 4–7, nibble |
| REQ | UIO 0 | UI 0 |
| Command | UIO 1–2 | UI 1–2 |
| Engine select | None | UI 3 |
| ACK | UIO 3 | UO 0 |
| Readback | UO 0–3 | UO 1–4 |
| Running | UO 4 | UO 5 |
| Done or paused | UO 5 | UO 6 |
| Error | UO 6–7 | UO 7: loader error or core fault |
| Protocol P0–P3 | UIO 4–7 | Engine 0: UIO 0–3; engine 1: UIO 4–7 |
| Pico UIO output-enable mask | `0x07` | **`0x00`** |

For `flex-v2`, SDA/SCL/event are UIO 0/1/2 on engine 0 and UIO 4/5/6
on engine 1. Do not attach the legacy control wiring to two-engine protocol
pins. The protocol's open-drain pull-ups, shared ground, voltage compatibility
and final board identity still require the board/shuttle checks in the assembly
guide. Selecting a profile does not establish those electrical facts.

There is one shared request toggle. Use one loader object and select engines
through it; serialize complete operations. Two independently constructed
controllers can corrupt framing. Keep the project clock running during
continuous loading, arming, handshakes and watchdog waits. Manual stepping is
an isolated smoke-test mode and cannot preserve a peer's real-time output.

Every reset, reselection or power loss invalidates the transport object.
Perform startup, create a fresh controller, then reload the required programs. A
one-bit ACK cannot reliably reveal an intervening reset. A `flex-v2` transport
failure invalidates the link without silently resetting both engines; explicit
`close()` is a global shutdown.

The current high-level host API supports snapshots during a healthy pause. It
rejects RX snapshot commands after an execution fault, even though the RTL
has broader readback support. Do not rely on it to preserve post-fault RX data;
STOP clears execution state.

## Board and Linux host

The [manual loader](../demo/asic-bringup/README.md) and
[continuous-clock controller](../demo/asic-bringup/CONTINUOUS.md) accept
`hardware_profile="flex-v2", design_profile="flex-v2", engine=0` (or 1).
The two profile declarations must agree before pin I/O. They are operator
assertions about the selected design, not automatic silicon detection.
Copy `flex_host.py` with the board adapter; the source contract checks that it
matches the independently exercised two-engine transport.

The [Linux host bridge](../experiments/linux_host_bridge/README.md) validates
profile, engine, firmware and SDK/board declarations before accepting an ARM
receipt. It preserves the Linux GPIO ABI and the actual 64-word trigger image;
those lengths must not be changed just because instruction capacity grew.

The SDK-shaped fixtures exercise the actual Python adapters against public RTL
pins. The real-kernel fixture runs the preserved Linux driver variants under
QEMU. Neither is a connected physical board, real GPIO electrical measurement
or a real-time guest-to-pin timing result.

## Program and timing tools

Use `profile="flex-v2"` in the general assembler and program generators.
Omitting it retains the 64-word legacy contract. The extended JPIN target uses
instruction bit 9; pin and level bits keep their meanings. JMP and LOOP have
seven-bit targets. An unwritten instruction or a fetch after word 127 faults.

Timing JSON contracts use `"hardware_profile":"flex-v2", "engine":0`.
[The timing tool](archive/notes/program-timing-toolchain.md) now checks those contracts against
`flex-v2` public pins, including code relocated above word 63. Predictions are
made before the independent RTL replay. Dropping JPIN's high target bit must
produce a mismatch. The full-capacity UART example uses all 128 words; padding
in boundary tests is not counted as an application.

The three-exchange nibble transport has different host latency from the old
byte interface. This migration does not transfer old host-assisted deadlines.
An already armed autonomous trigger still runs without host exchanges.

## Reviewer and OCaml paths

From a committed current checkout:

```sh
./demo/reviewer/run.sh --hardware-profile flex-v2 \
  --output build/flex-reviewer-local
```

This clones the committed source, builds or reuses the pinned local runtime,
then runs offline with read-only sources. It runs architecture, shared-host,
assembler and timing chapters, plus the complete eight-candidate recipe
chapter on **both engines**. The page binds unchanged RTL to the retained
physical receipts. It does not copy old single-engine outcomes into `flex-v2`
chapters. Add `--fresh-runtime` to request a fresh dependency build.

The complete Linux and board migration checks have separate commands and
receipts because they require their pinned kernel/SDK fixtures. See
[Linux integration](../experiments/linux_integration/README.md),
[the interrupt race sweep](../experiments/race_window/README.md),
[board loading](../experiments/asic_board_loader/README.md) and
continuous arming in the original engineering checkout.

```sh
python3 tools/qualify_trigger.py --hardware-profile flex-v2 --engine 1 \
  --recipe experiments/recipe_preflight/example.json --output build/check-flex
python3 demo/ocaml-trigger/verify.py --hardware-profile flex-v2 --engine 1 \
  --output build/check-flex-ocaml
```

The recipe compiler still emits the repaired 64-word program. The new capacity
is available for other programs; the checker does not claim arbitrary-program
correctness. Its 120 histories retain short reads, unrelated traffic, timing
phases and the known broken firmware control.

## Inspect the retained evidence

The [migration summary](../results/flexibility_migration.json) binds the board,
Linux, timing and reviewer receipts separately. Raw logs and failed controls
remain available. Check the stored copies without launching a simulator:

```sh
python3 tools/check_flex_migration_evidence.py
```

This checks file and archive-member identities. It does not redo functional
acceptance, fetch dependencies, or simulate physical hardware.

## Current release and preserved history

The original complete submission package, nine chapters and routed replay are
bound to the single-engine release at `c23ef8aecb6926b8cb5cf50fa44df7f374e9a855`.
Reproduce that frozen package from that commit. The current entry above
has its own receipts and explicit profile. Old pin traces, area comparisons
and host latency measurements remain evidence for their original circuit.

The current submission files select the two-engine top. The legacy
`src/project.v` and `src/programmable_output.v` remain available for historical
tests, but are not listed as submission sources in `info.yaml`. The default
`test/Makefile` exercises `flex-v2`; use `HARDWARE_PROFILE=legacy-v1` explicitly
for the old top. Program generators and board tools retain legacy defaults for
compatibility, so keep the explicit profile argument in every current command.

Use [the release instructions](../demo/submission/FLEX-README.md) and
`./demo/submission/flex.sh --fresh-runtime` for the current package workflow.
The package receipt identifies the exact committed source, fresh checks and
retained evidence. Historical migration JSON describes the pre-promotion state
when those tests ran; it is preserved, not rewritten to imply a later run.

Publication, submission and manufactured-hardware qualification remain
separate steps. Keep the repository private until publication is explicitly
authorized. Final shuttle electrical limits and delivered-board identity still
need confirmation before physical bring-up.
