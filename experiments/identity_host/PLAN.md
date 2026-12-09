# Candidate host verification

Before execution, require the complete identity tuple, coherent snapshot flags,
exact uploaded words and an invalid tail through address 127. A mismatch must
prevent START. Validate inputs before any I/O. Do not cache identity across
reset or silently fall back to unverified uploads on an older circuit.

Run the actual portable host over public UI/UO ports in Icarus at 25 ns. Cover
both engines, 1/53/128-word images, invalid and valid-zero words, replacement,
running/paused refusal, and a real old-circuit refusal. Exercise a peer output
loop while reading the other engine. The separate identity/readback RTL bench
checks cycle-exact UART isolation and independently decodes its frames. Capture
the commands, responses and public
outputs. This deterministic clocked fixture pauses simulated time between host
requests; it is not physical controller latency or board-firmware validation.

Unit controls corrupt identity fields, flags, instruction data and tail validity.
They must be rejected before START. Invalid image/address inputs must perform
no I/O. Existing upload tests must still pass with their unverified default.

These are candidate-only files in a detached worktree. The qualified main
checkout, frozen release and prior evidence remain unchanged.
