# Identity and stopped instruction readback candidate

This isolated candidate adds a hardware identity and explicit instruction validity
readback to the existing loader. The protocol and the plan declared before testing
are in [PROTOCOL.md](PROTOCOL.md) and [PLAN.md](PLAN.md). The core lends its existing
instruction and validity fetch port to diagnostics while stopped, including no
second 128-word data read mux. PAUSE remains running and rejects instruction reads.
Legacy status, RX and route selectors retain their prior behavior.

Run from the repository root with `iverilog` and `vvp` on `PATH`, or provide
`--iverilog` and `--vvp` explicitly. Source ZIPs are supported; the baseline
comparison uses the separately retained, hash-pinned RTL shipped in the tree:

```sh
python3 experiments/identity_readback/run.py --output build/identity-readback-new
```

The output directory must be new. Each attempt snapshots sources, records commands,
logs, hashes and tool identities, and retains failure reports. The deliberately
corrupted upload is expected to exit nonzero with `PROGRAM_MISMATCH` for engine 1,
address 73. The runner treats any other control failure as a failure of the run.

The first attempt, `build/identity-readback-01/result.json`, passed without an
implementation correction. Its public-port fixture completed 14 cases, 1,284 word
reads and 88,735 checks. Coverage includes all 128 addresses in both engines,
engine/address-dependent patterns plus zero/ones/alternating/boundary patterns,
overflow rejection, invalid words, reset/CLEAR, staging preservation, running and
paused rejection, malformed frames, snapshot coherence and expiration, and legacy
RX/status/routes. A peer UART matched the unstressed reference on all 24,895
observed cycles; an independent serial decoder recovered 19 copies of A5.

A separate top-level differential run passed all 10 existing loader contract cases
against base `9c9ca33`, comparing ACK, status and pads every clock. The existing
core differential harness was expanded to include the byte-operation words and
accumulator state: all 65,536 encodings in four reachable seed states, 256 mixed
programs and five boundary controls matched over 8,618,937 cycles. This is finite
RTL evidence, not formal equivalence or electrical/timing qualification.

The build-profile constant identifies this candidate lineage. It does not measure
the supplied clock. Parent experiments evaluate preliminary mapped area/timing
separately. Nothing here promotes the candidate to main or changes the frozen
20 MHz release, current 40 MHz timing evidence, or paper/Overleaf artifacts.
