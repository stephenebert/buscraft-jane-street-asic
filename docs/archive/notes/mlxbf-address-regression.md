# MLXBF address-field regression

The [September 3, 2026 patch](https://lists.openwall.net/linux-kernel/2026/09/03/2545)
reports corruption of the BlueField I2C master gateway word when SMBus flag
bitmasks are shifted into single-bit control fields. This experiment reproduces
that arithmetic defect. It does not establish a new hardware architecture.

Run:

```sh
python3 experiments/mlxbf_address_regression.py
```

The script downloads the [exact upstream source](https://github.com/torvalds/linux/blob/d1f112e2fa9b7f60f5dfa51118a0dad57fd3df88/drivers/i2c/busses/i2c-mlxbf.c),
checks its SHA-256 and Git blob ID, and applies the published patch with exact
hunk context. The resulting blob also matches the patch's advertised ID:

| Source | Git blob |
|---|---|
| Original | `24ccc4546ab881c0707aef9f4648f4387bc55dd4` |
| Patched locally | `93fc9f0ba72cfdcf154f2884938f02349a2c41b6` |

It compiles the original and patched flag extraction with the unchanged gateway
word construction and constants extracted from that source. Only local wrappers
and fixed-width type/rotation helpers are supplied. Full downloaded Linux source
and the generated GPL-2.0 C file remain under `build/mlxbf-address-sources/`.
This is a published patch applied locally, not a claim that the fix has merged.

Results in the saved report (`results/mlxbf_address_regression.json`, not included):

- 8,192 address/flag/guard/direction/stop cases and 2,048 length controls match an
  independently written integer formula for both C versions.
- One additional compiled control preserves local flags across a first
  `SMBUS_OPERATION | SMBUS_BLOCK | WRITE` operation and a subsequent `READ`.
  The original still constructs address `0x30` instead of `0x20`; the patched
  version constructs `0x20`. The later operation does not clear the flags.
- The original and patched gateway words differ in 1,536 primary cases.
- The original address field differs from the requested address in 512 cases,
  including 256 read-word cases. The fixed address field is correct throughout.
- With active SMBus block mode, the original field is `address | 0x10`. This
  changes 64 of the 128 possible address values. The same field also exists in
  write words; this test does not claim that the controller uses it to transmit
  write addresses instead of the data descriptor.
- PEC alone does not alter the address field. Its original bitmask contaminates
  the write-length field while failing to set the intended PEC bit.

These are register-construction cases, not 10,241 complete bus transactions.
The address sweep includes reserved values as arithmetic controls. The operation
index 1 cases begin with zero local flags and test the extraction guard; they do
not execute a preceding operation whose flags could remain active.

The report also contains a **hypothetical** pair of responders. A requested read
at `0x20` becomes `0x30` in the original word when block mode is selected. With
only a responder at `0x20`, a simple address router finds no match. With another
responder at `0x30`, that router instead returns the second responder's payload.
The fixed word selects `0x20` in both cases.

That fixture assumes the controller emits the decoded address and the second
responder accepts a read. It omits command writes, block-count handling, ACK/PEC
checking, controller status, and pin timing. No reported field incident of a
second target silently hiding this fault has been established.

This is a useful conventional driver regression. A software field-construction
test already exposes it, and a conventional address-dispatch target could model
the illustrative responders. The fixture starts its targets with different addresses and payloads; the
current frontier experiment initializes every receiver identically and does
not implement that setup. This is a limitation of the tested configuration,
not a claim that the representation could never be extended. The regression
does not provide an application that requires receiver-population compression.
