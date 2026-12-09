# Historical OCaml trigger example

The client supports explicit `legacy-v1`, fixed-bank `flex-v2`, and configurable
`flex-v3` profiles. For routing, pass `~hardware_profile:"flex-v3" ~engine:1`
with `~pin_mapping:[2;5;0;7] ~writable_mask:4` to `Trigger.qualify`, or the
corresponding command options below. The checker binds the physical map into
its report and reconstructs the event from actual public pins.

For the submitted chip, use the [50 MHz examples](../../examples/README.md).
The commands below require the private engineering repository
`stephenebert/buscraft`. Run them from its root to select the original recipe compiler.

```sh
git worktree add --detach ../protocol-emulator-ocaml-review \
  21fdc313170cb52f362061684a56409275f143d5
cd ../protocol-emulator-ocaml-review
```

This preserves the current checkout. The recipe experiment pins its compiler
and auditor together; later assembler changes are deliberately refused by its
source checks. All commands below run from this qualified worktree, where
`~root:"."` selects the matching checker. Do not change the historical hashes.

```sh
python3 -B demo/ocaml-trigger/verify.py --hardware-profile flex-v3 --engine 1 \
  --pin-mapping 2,5,0,7 --writable-mask 4 \
  --output build/ocaml-routed-new
```

The verification command compiles the actual OCaml client, checks repaired and
preserved short-read firmware, and retains invalid-input/existing-output controls.
The earlier fixed-bank and legacy receipts remain evidence at their original
revisions; they are not routing qualification. A claim for Buscraft requires a
fresh receipt from the command above. See the
[routing reviewer contract](../../docs/archive/reviews/routing-reviewer.md).

An OCaml test application can describe the peripheral access it cares about,
then refuse to use firmware that fails the existing recipe check. This example
targets an MCP23017 interrupt-flag read: device `0x20`, pointer `0x0e`, the third
data-bit falling edge of the second returned byte. The ASIC observes SDA/SCL on
P0/P1 and emits a one-shot rising event on P2.

```ocaml
let recipe : Trigger.recipe =
  { address = 0x20; pointer = 0x0e; data_byte = 1; fall_in_byte = 3 }

let verdict =
  Trigger.qualify ~root:"." ~output:"build/ocaml-check"
    ~hardware_profile:"flex-v3" ~engine:1
    ~pin_mapping:[2;5;0;7] ~writable_mask:4 recipe
```

`Qualified` means all 120 declared histories passed. `Rejected` means the
simulation completed but the candidate failed a behavioral check. `Invalid`
means the check did not complete correctly. Invalid recipe ranges raise
`Invalid_argument`; the command-line example maps that to exit 2.

OCaml supplies the request and invokes `tools/qualify_trigger.py` through an
argument array, without a shell. The existing Python compiler emits instruction
words; the testbench loads them through the public request/ACK interface into
the explicitly selected RTL. The independent observer decodes raw pin traces.
There is no OCaml hardware compiler, alternative oracle or new chip logic here.

## Run the complete example

Requirements: Python 3, a running **local** Docker daemon and OCaml 4.14 or later
with its `Unix` standard library. No Dune, opam packages or third-party OCaml
libraries are needed. OCaml's [installation guide](https://ocaml.org/install)
describes installation options. This example was tested with OCaml 4.14.2 on
macOS ARM64; the existing simulator runtime is Linux ARM64.

From the qualified worktree's root, choose a new evidence directory:

```sh
python3 demo/ocaml-trigger/verify.py --hardware-profile flex-v3 --engine 1 \
  --pin-mapping 2,5,0,7 --writable-mask 4 --output build/ocaml-example-check
```

Use `--ocamlc /path/to/ocamlc` for a compiler outside `PATH`. The command builds
the client in the evidence directory, invokes it against repaired and old
firmware, and retains logs, exact source bytes, programs, raw traces and
`receipt.json`. The first simulator setup can download the dependencies pinned
by `demo/reviewer`; each simulation executes offline. To reuse a compatible
local image, add `--runtime-image IMAGE_ID`. A cached runtime is recorded as
cached, not a fresh dependency build.

The verification must observe:

| Check | Required result |
| --- | --- |
| Repaired 64-word firmware | 120/120 histories pass; exit 0 |
| Preserved 61-word firmware | 96/120 pass; candidate rejected; exit 1 |
| Full target read | One event inside the selected edge window, both images |
| Short read, NACK, STOP, unrelated traffic | No event with repair; false event with old image |
| Invalid device address / reused evidence directory | Exit 2; no new qualification |

These checks reproduce a known firmware defect. This checkout contains
the [results for both engines](../../results/pin_routing_ocaml/README.md).
The private engineering checkout includes the raw archives for the offline checker.

## Use the built client directly

After the verification above:

```sh
build/ocaml-example-check/client/qualify-trigger \
  --root . --hardware-profile flex-v3 --engine 1 \
  --pin-mapping 2,5,0,7 --writable-mask 4 --output build/another-trigger-check
```

Add `--candidate path/to/program.hex` to qualify existing firmware. Add
`--address 0x21` when the same device is configured at another seven-bit address.
The other three fields are explicit in `example.ml`. For use in an existing
OCaml application, compile `trigger.mli` and `trigger.ml`, link `unix.cma`, and
call `Trigger.qualify` with a new output directory. Optional arguments are
`python`, `runtime_image`, `candidate`, `hardware_profile`, `engine`, `pin_mapping` and `writable_mask`.

The checker exports `run/result/qualified.hex` only after a pass. Its report,
including failed histories, is at `run/result/report.json`. See the
[recipe guide](../../experiments/recipe_preflight/README.md) for supported inputs,
the 120-history family and timing limits. A pass is bounded digital evidence;
this client does not operate a physical board, prove silicon behavior or
demonstrate faster debugging than another workflow.
