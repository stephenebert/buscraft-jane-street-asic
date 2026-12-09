# Current-core independent instruction replay

This check executes the adopted diagnostic core against a separate next-state
model of the documented instruction set. The model uses numeric encoding ranges
and integer arithmetic; it neither imports the assembler nor uses the preceding
RTL as the expected result. The [instruction contract](../../docs/archive/notes/flex-v3-capabilities.md)
is its specification. The production circuit is unchanged.

## Coverage

| Sweep | Cases | Purpose |
| --- | ---: | --- |
| Every 16-bit word in 16 constructed states | 1,048,576 | Decode validity, legacy instructions, accumulator instructions and PC boundaries 0, 1, 126 and 127. The states vary synchronized inputs, RX, TX, accumulator and loop counter. |
| All two-byte operands for XOR and addition | 131,072 | Every accumulator/RX pair, including carries and modulo-256 wrap. |
| All accumulator/polynomial pairs for both CRC shifts | 131,072 | Both feedback polarities and every polynomial byte. |
| Accumulator transfers to TX and RX | 512 | Every accumulator value, with independently initialized destinations. |
| Control and diagnostic boundaries | 32 | Reset/disable/CLEAR/STOP/START, pause and host writes, expiry priority, invalid fetch, stopped writes and readback masks. |

The first four rows total **1,311,232 instruction transitions**. The encoding
sweep includes 177,008 legal and 871,568 invalid-in-state cases. Invalid cases
include LOOP with a zero counter; they are not all reserved word encodings.
The 32 additional checks comprise 26 clocked control cases and six
combinational readback cases.

The oracle compares pin latches and output enables, RX/TX, accumulator, loop and
wait counters, watchdog, PC, execution flags, all program-valid bits and the
readback outputs. Running-fetch tests deliberately use a different host address,
including disagreeing validity bits. A fault changes the fetch port to the host
address, which the expected readback checks account for.

Twelve deliberately broken source copies challenge fault output release, JPIN's
high address bit, RX reversal, XOR/addition, both CRC feedback bits, accumulator
transfers, reserved operands, the running fetch address and readback masking.
Every copy must compile and then fail with a contextual next-state mismatch.
A compiler failure, timeout, missing success marker or generic runtime error
never counts as detecting a defect.

## Run it

Use Python 3.10+ and Icarus Verilog/VVP with SystemVerilog support. A source ZIP
is sufficient; this command does not need Git, network access, Docker or a
private evidence download. From the repository root:

```sh
python3 -B experiments/current_core_transition/run.py \
  --output build/current-core-transition-new
```

If the tools are not on PATH, add `--iverilog /absolute/path/to/iverilog` and
`--vvp /absolute/path/to/vvp`. Use a new output directory for each attempt.
Compilation is limited to 60 seconds per variant and execution to 600 seconds;
an interrupted attempt remains a failure and keeps its logs.

A passing `report.json` has `status: passed`, one accepted baseline and twelve
accepted defect controls. The baseline prints both exact final markers:

```text
PASS current instruction transition cases 1311232
PASS current control cases 32
```

The runner verifies the current core and prospective plan hashes, snapshots
all inputs and generated mutants, records tool identities and commands, and
rechecks input stability at completion. `plan.json` pins the acceptance counts,
fixture and mutation definitions. It is not an externally signed attestation.

## Limits

The states, including synchronizer registers, are constructed directly. These
checks do not prove reset reachability, cover every core state or every input
history, or qualify synchronizers, metastability, routing or the loader protocol.
Arithmetic coverage is exhaustive only over the stated byte operand grids.
The diagnostic examples check core ports, not serial loader framing.

The fixture's nominal 10 ns clock is a simulation scheduling choice. It is not
an operating-frequency result. These are functional digital checks without
SDF delays or board/silicon measurements. The independent model and its finite
defect controls can themselves miss mistakes; retained application, formal and
hosted implementation checks provide separate evidence.

The [older frozen-core replay](../../docs/archive/notes/core-transition-replay.md) and all of
its source copies and observations remain unchanged. Its results do not transfer
to this circuit merely because the instruction sets share operations.
