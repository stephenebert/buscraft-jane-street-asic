# Identify the circuit and check an upload

This optional host reads the new circuit identity, loads a program, then checks
all 128 instruction slots. It checks both the program and its invalid tail. A
valid zero instruction differs from an empty slot. Successful verification
leaves the selected engine stopped; the caller decides when to START.

The feature is a candidate in this detached checkout. The released circuit does
not implement these commands and is explicitly rejected. Existing upload APIs
keep their current behavior.

## Reproduce

From the checkout root, with Python 3 and Icarus Verilog installed:

```sh
python3 -B experiments/identity_host/run.py \
  --tools /absolute/path/to/iverilog-and-vvp-directory \
  --output build/identity-host-new
```

Use a fresh output directory. The command runs 21 host-policy and existing
upload tests, then 15 cases against the actual candidate RTL. It also compiles
the qualified older circuit from commit `9c9ca33` and requires its refusal before
any program writes. Logs, source snapshots, command exchanges and public-pin
traces are retained. No hardware, service or hosted job is used.

The policy tests deliberately corrupt identity, data and validity flags. They
also reject an incompatible declared hardware profile before I/O. RTL cases
cover both engines, 1/53/128-word uploads, valid zero words, replacement, CLEAR,
running/paused refusal and actual execution of a verified byte-operation
program. A peer holds its output while the other engine is fully read back.
The separate [RTL test](../identity_readback/README.md) checks cycle-exact peer
UART isolation and deliberately corrupted instruction storage.

## Use

After controlled reset, attach one shared `diagnostic_host.Link` to callbacks
that drive UI, sample UO and advance core clocks. Use its `.engine(0)` and
`.engine(1)` views. Do not create another independent link alongside an already
active loader: the request toggle and clock ownership belong to the chip.

```python
from diagnostic_host import Link

link = Link(write_ui, read_uo, advance_clocks)
engine = link.engine(0)
identity = engine.identify()
receipt = engine.replace_verified(words)
# Check/configure the intended routes before an explicit engine.start().
```

For typed assembler images, `tools.diagnostic_upload.upload_verified_program`
retains the existing image and ISA checks before any pin I/O. Byte-operation
images still require explicit `hardware_instruction_set='byte-ops-v1'`.

`read_instruction(address)` requires an already-stopped engine and does not
STOP it implicitly. `replace_verified(words)` deliberately replaces the
selected engine, as the existing `replace` API does. PAUSE is still running.
On a fault or sticky loader error, explicitly STOP the selected engine before
identifying or verifying again. A transport failure requires controlled reset
and a new link, following the existing host contract.

An engine state change during an identity read invalidates the snapshot. Retry
after its state is stable, or after an explicit STOP. This prevents a partially
read diagnostic value from being accepted as a complete result.

This is an opt-in bring-up check with many serial transactions, not a faster
upload path. Identity says which interface the circuit implements; it cannot
measure its clock, identify the board, validate external wiring or certify
timing. The board-specific Loader and continuous-clock adapter have not yet
been migrated to this candidate. The fixture advances simulated time only on
requested clocks. It does not measure controller latency and uses no SDF.

## Retained test development failures

Attempt `build/identity-host-01` compiled but its pipe fixture blocked while
scanning trailing whitespace. Removing the trailing whitespace from the
testbench's input format fixed the transport. The failed observation remains;
no RTL or acceptance condition changed to resolve it. Attempt 02 passed the
RTL cases. The later profile-label review fix is covered by attempt 03.
