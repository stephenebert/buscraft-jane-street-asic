# New output programs after the hardware freeze

This experiment adds PS/2 keyboard-to-host bytes and 26-bit Wiegand
reader-to-panel output using ordinary downloadable programs. It changes no
RTL, instruction encoding, layout or clock constraint. The production
generators are [ps2_program.py](../../tools/ps2_program.py) and
[wiegand_program.py](../../tools/wiegand_program.py).

The [protocol plan](../../docs/postfreeze-protocol-plan.md) was committed as
`cfba513` before either program was implemented. It fixes the cases, timing
windows, deliberately faulty programs and unsupported operations. Neither
protocol is called a blind held-out benchmark. Earlier EEPROM, 1-Wire and SWD
work remains separate.

## Circuit and observation boundary

Both engine placements run at 40 MHz on the RTL at
`7618e9259abf21a20e74d1504e342b2a3f5e75df` and the final routed netlist from
Tiny Tapeout run `45102735164`, SHA-256
`c317725c4ce3e4a1f6edc17c7be701c05ed2a07f5564078b03c6fd2144cc5680`.
Inputs, output values, output enables and resolved pin changes are captured.
Programs are uploaded through the public UI/UO handshake, with route readback.
The testbench does not write internal program memory or generate the DUT's
protocol outputs.

[decode.py](decode.py) reconstructs the wire frames independently. It imports
neither generator nor the DUT model. Besides framing, parity and timing, it
checks raw pin resolution, low/release drive, final idle and output release.
Fault controls must also finish with the public paused/done status and no DUT
fault; an intended parity error cannot hide an unfinished or electrically
invalid run.

## PS/2 measured result

`attempt-05` completed all 68 selected runs. The same 41-word image shape
transmits one byte per load; the twelve positive byte cases are
`00 FF 55 AA 1C F0 1C E0 14 E0 F0 14`. There is no host action between bits.

| Check, across both engines and both models | Observed result |
| --- | --- |
| Twelve byte cases and a 200 us pre-frame inhibition | All 52 frames decoded correctly, including start, eight LSB-first bits, odd parity and stop. |
| Flipped parity, low stop, or 20 us Clock halves | All 12 deliberately faulty captures rejected for the intended reason. |
| 2 ms host Clock inhibition during a frame | All four captures contained only four falling-edge samples. Transmission was interrupted; no abort/retry was implemented. The program still finished paused with both outputs released. |
| RTL/gate comparison | All 34 paired traces matched byte for byte. |
| Original-model crosscheck | The adapted Verilator good-00 traces on both placements matched the original Icarus gate captures from `attempt-04` byte for byte. |

Positive Clock high and low phases were exactly **40.000 us**. Initial Data
setup was **20.000 us**. Actual in-frame Data changes were **20.000 us** after
the previous Clock rise and before its next fall. Both pins were high for
**50.187498-50.587498 us** before the initial Data transition. Idle qualification
polls every eight clocks (200 ns). The fixed 512-unit watchdog allows a bounded
inhibited start; it does not promise an indefinitely queued byte.

Mid-frame inhibition is an unsupported operation, not a conformance pass.
Those captures have `frame_bit_count` and `clock_low_timing` errors; their
longest Clock-low phase is 2,010 us. Host command reception, ACK/resend/reset/LED
commands, keyboard-matrix and typematic behavior, OS keyboard-driver operation,
and physical 5 V/rise-time validation are outside this bounded transmitter.

## Wiegand measured result

The 118-word program emits one complete 26-bit H10301 credential per load.
Its simultaneous-line fault variant uses 122 words. Facility and ID are sent
MSB first with leading even and trailing odd parity, using low/release D0/D1
pulses. The declared target is 50 us low and 2 ms falling-edge intervals.
`attempt-07` completed all 44 selected runs: six credentials and five faulty
variants on both engines in both models.

| Check, across both engines and both models | Observed result |
| --- | --- |
| Six credentials | All 24 captures decoded as 26 nonoverlapping pulses, the expected facility and ID, leading even parity, trailing odd parity and final idle. |
| Flipped leading or trailing parity, 25-bit truncation, simultaneous lines, or 5 us pulses | All 20 faulty captures rejected for the intended reason. |
| RTL/gate comparison | All 22 paired traces matched byte for byte. |

The worked example `(170,31527)` decoded as the published
`11010101001111011001001110` on both engines in both models. Nominal low widths
were **49.925-50.050 us**, falling-edge intervals **1,995.575-1,995.900 us** and
high gaps **1,945.650-1,945.850 us**. All met the predeclared nominal windows
and the separately checked published guideline windows. The earlier two-capture
RTL smoke remains `attempt-06-wiegand-rtl-smoke`; it is not added to the complete
matrix's capture count.

The scope is output only: no RF/card reading, authorization, Wiegand input,
other credential formats or electrical/cable interoperability. A finite frame
exceeds the hardware watchdog's maximum 26.208 ms budget at 40 MHz, so this
program explicitly disables the watchdog. Continuous clocks and ordinary
execution of the unchanged loaded image are required.

## Functional simulator compatibility

The original Icarus smoke processes first reached their 240-second guard.
Longer Icarus runs then completed the good-00 gate frame on both engines in
about 282 seconds each. Their raw results are retained, including the initial
incomplete attempts.

Verilator initially failed before firmware loading because its `$recrem`
handling left the IHP cell model's `delayed_RESET_B` undriven. The separately
committed [simulator amendment](../../docs/postfreeze-simulator-amendment.md)
permits a testbench-only zero-delay reset alias. The original netlist and both
cell-model files remain byte-identical. [simulation_adapter.sv](simulation_adapter.sv)
binds the alias only for Verilator functional gates; no adapter is used in the
full Icarus gate run.

The retained cell fixture has 22 observed checkpoints. Original Icarus,
alias-equipped Icarus and alias-equipped Verilator agree at every checkpoint.
The unadapted Verilator negative control has five mismatches. The first two
compatibility attempts, including an Icarus duplicate-driver problem, remain
in the history. This bounded compatibility check and the complete Icarus
frame comparison do not establish general four-state or analog equivalence.

All these gates are **functional, without SDF or timing checks**. Ignored
zero-delay specify paths are disclosed in the logs. The separate 100 ns HX711
propagation-delay study keeps its original evidence. These new output tests
add no pad, board or silicon measurements.

## Reproduce and inspect

The complete experiment contains **112 captures**: 76 valid frames (52 PS/2,
24 Wiegand), 32 rejected faulty controls (12 PS/2, 20 Wiegand), and four PS/2
mid-frame interruptions recorded as limitations. All **56 RTL/gate pairs**
match exactly. The [E63 result record](../../results/postfreeze_protocols_20261124.json)
gives the historical packet’s checksum. Its [verifier](verify.py) uses
Python 3.10 or newer and the standard library. The 50 MHz release omits
this earlier packet. The packet generalizes local paths in
its simulator logs and receipts and updates the corresponding file records. Its
pin captures, firmware, cell models, netlist and verifier are byte-identical
to the original run. The decoder and verifier passed all 3,104 checks.

The packet retains all execution and compatibility attempts, including timeouts,
preparation failures, the initial smoke runs, the compiler optimization smoke
and the verifier correction. Source closures, images, commands, versions,
raw observations and failure records are included. Compiled binaries and object
trees are omitted and inventoried. The verifier re-decodes the raw pin changes
and checks case completeness and source bindings. Its toolchain supplement is
explicitly an after-build observation, not a pre-build attestation. A packet
checksum authenticates bytes only relative to a trusted receipt.

For a fresh run, use a source checkout or source ZIP, the extracted packet and
local Icarus and Verilator executables. Run these commands from the source root and
choose unused output directories. `run.py --help` and `check_adapter.py --help`
list the tool and gate-source path options. The packet's `attempt-05` source
closure supplies the exact, hash-checked final netlist and original cell models;
`attempt-04` supplies the completed original-model Icarus gate crosscheck.

```sh
packet=/absolute/path/to/buscraft-postfreeze-protocols
gates="$packet/attempts/attempt-05/sources/gates"
tool_bin=/absolute/path/to/local/bin
python3 -B experiments/postfreeze_protocols/check_adapter.py \
  --output build/postfreeze-cell-compat-fresh --gates "$gates" \
  --iverilog "$tool_bin/iverilog" --vvp "$tool_bin/vvp" \
  --verilator "$tool_bin/verilator"
python3 -B experiments/postfreeze_protocols/run.py --protocol ps2 \
  --output build/postfreeze-ps2-fresh --simulator verilator --gates "$gates" \
  --compatibility build/postfreeze-cell-compat-fresh \
  --icarus-crosscheck "$packet/attempts/attempt-04" \
  --iverilog "$tool_bin/iverilog" --vvp "$tool_bin/vvp" \
  --verilator "$tool_bin/verilator" --workers 4 --timeout 1800
python3 -B experiments/postfreeze_protocols/run.py --protocol wiegand \
  --output build/postfreeze-wiegand-fresh --simulator verilator --gates "$gates" \
  --compatibility build/postfreeze-cell-compat-fresh \
  --reuse-build build/postfreeze-ps2-fresh \
  --iverilog "$tool_bin/iverilog" --vvp "$tool_bin/vvp" \
  --verilator "$tool_bin/verilator" --workers 4 --timeout 1800
```

Before executing, the runner verifies the archived plan, simulator amendment
and frozen RTL against the SHA-256 values shared with the offline verifier.
When the original commits are available locally, it also compares the committed
files. The result records the check used for each file and retains the original
commit IDs as provenance. The compatibility runner verifies the amendment the
same way. A fresh Verilator gate run requires the matching passed compatibility
receipt. Compiled builds are reused only after their complete input closure and
binary hashes match. These commands run the complete declared matrices and
retain unsuccessful attempts.
