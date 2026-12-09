# Board-delay sensitivity replay

This experiment asks whether the current 64-word input trigger still recognizes
the intended transaction when ideal bus edges are replaced by declared line
delays. It runs the production RTL and the exact saved CMOS5L routed circuit.
It is a bounded circuit-and-interconnect model, not a measured PCB or silicon.

`plan.json` fixes seven traffic histories, three phases, six loading profiles
and both implementations before execution: **252 runs**. Five profiles use
50–200 pF total line capacitance and 4.7 kΩ pull-ups with selected ±5% resistor
corners. The sixth deliberately uses 400 pF and must fail the rise-time gate,
even if the trigger behaves correctly. Both original plan files and the
pre-execution source-review clarification are retained.

The bus has 6 µs commanded high/low phases (approximately 83.3 kHz), 7 µs
framing guards and explicit data setup. A target-drive change is delayed by
3.45 µs and then subjected to line RC. This is extra synthetic stress; it is
not a claim that the sum equals the MCP23017's specified output-valid deadline.
The [source review](../../docs/archive/notes/board-delay-envelope-sources.md) explains the
component limits, RC equations and threshold conventions.

Each receiver has its own delayed SDA/SCL view. MCP recognition uses the
guaranteed-high 0.8 VDD level; the ASIC uses selected 0.5/0.8 sensitivity
thresholds and 0–100 ns extra input delay. The latter are engineering
assumptions, not characterized pad bounds. Actual P2 output is propagated
through a selected output delay and a 450 ns register-recognition bound.
The auditor also projects the separate 600 ns interrupt bound. This is not a
complete MCP internal model, Linux execution or IRQ/read-clear simulation.

The independent observer decodes both receiver views, checks actual protocol
pin ownership, reconstructs bytes and framing, measures timing from those
edges and locates the observed stimulus within the intended byte. It keeps
functional behavior separate from electrical-envelope acceptance. It checks
source and physical-input identities, actual loaded image files, compile
commands and matching RTL/routed traces. Functional mapped cells do not
contain extracted delays; the earlier block STA remains separate evidence.

## Reproduce locally

Use the already installed Linux ARM64 reviewer/runtime described by the
[Linux integration instructions](../linux_integration/README.md). From the
repository root, choose a new output directory. This command accesses no
hardware and disables container networking:

```sh
docker run --rm --network none --read-only --tmpfs /tmp --cpus 4 --memory 3g \
  -v "$PWD:/work" -w /work protocol-linux-integration:20261004 \
  python -B experiments/board_envelope/run.py --output build/board-envelope-new
python3 -B experiments/board_envelope/audit_v2.py build/board-envelope-new \
  --output build/board-envelope-new/audit-v2.json
python3 -B experiments/board_envelope/test_audit.py build/board-envelope-new \
  --output build/board-envelope-new/audit-controls.json
```

The runner uses three independent simulation workers. The first sequential
attempt at `build/board-envelope-01` was stopped to use available local CPUs;
its partial logs and explicit interruption record remain. The subsequent
`build/board-envelope-02` uses the same declared cases and acceptance limits.
Do not describe the interrupted attempt as either a complete pass or a chip
failure. Existing output directories are never overwritten.

`audit.py` is retained as the observer frozen with the second simulation.
The independently reviewed `audit_v2.py` matches concurrent execution receipts
by command identity and refuses malformed negative-control evidence. It is
saved separately with its own hash when run; it does not change the frozen
simulation inputs, models, cases or acceptance thresholds.

The real-board handoff also requires the [connection contract](../../docs/archive/notes/board-integration-contract.md)
and [board loader](../../demo/asic-bringup/README.md). The final shuttle's pad
limits, actual capacitance, Linux arming latency, external IRQ circuitry,
power and measured waveforms remain physical integration requirements.
