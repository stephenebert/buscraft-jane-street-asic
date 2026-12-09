# Candidate loader ABI 1.0

The existing request-toggle, ACK, engine selection and byte framing are unchanged.
New commands are complete bytes executed with operation 3. Existing selectors
0..5 retain RX/status/route behavior. New selectors 6..9 expose bits 3:0, 7:4,
11:8, 15:12 of one coherent diagnostic snapshot. Selector 10 exposes bit 1
`snapshot_present`, bit 0 `word_valid`; bits 3:2 are zero. Selectors 11..15 reject.
Absent snapshots return zero data and flags. A snapshot of an invalid program
location returns zero data and flags 2. A valid word or constant returns flags 3.

| Command | Constant or operation |
| --- | --- |
| 0x20 | Magic 0xBCF1 |
| 0x21 | Loader ABI 0x0100 (major 1, minor 0) |
| 0x22 | ISA 0x0002 (byte accumulator operations present) |
| 0x23 | Features 0x001F: bit 0 routing, 1 byte operations, 2 identity, 3 stopped instruction readback, 4 explicit instruction validity |
| 0x24 | Program depth 0x0080 words per engine |
| 0x25 | Build profile 0x0003: this identity/readback candidate lineage |
| 0x26 | Snapshot selected program address, without incrementing it |

Build profile 3 identifies this candidate. The frozen 20 MHz release and the
current 40 MHz byte-operation baseline do not implement this identity protocol;
they reject these commands. The constant is neither a clock measurement nor a
claim of timing closure. The host must explicitly select a known legacy profile
when identity is unavailable, and must never infer a frequency from an unknown
or absent identity.

Identity commands work in stopped, running and paused states, and do not clear an
existing loader error. Instruction readback requires stopped state (`running=0`),
no loader error, and a non-overflowed selected load address. PAUSE remains running
and is rejected. Select address using the existing operation 0, then command 0x26.
Readback does not increment the address, write memory, consume a staged low byte,
change routing, resume, stop, or start the engine. A rejected readback sets the
existing sticky loader error and removes the diagnostic snapshot.

Any new byte framing, non-diagnostic execute, malformed frame or bad selector
invalidates the diagnostic snapshot. Reset, disable and changes in running,
paused, done or fault invalidate it as well, including autonomous completion and
watchdog fault. Valid read selectors preserve the snapshot, so nibbles remain
coherent even when the host reads status or route between them. Commands 0x20..26
replace it atomically. RX snapshots remain governed by their legacy contract.

Reset/CLEAR invalidate instruction words without clearing storage bits. The
readback path masks invalid words to zero. The core uses its existing instruction
fetch mux with the load address while stopped; running execution always uses PC.
The feature introduces no second 128 by 16 read mux and no queue.
