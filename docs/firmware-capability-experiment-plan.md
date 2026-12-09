# Firmware-independent response limits: experiment plan

September 21, 2026. This is a new, bounded originality investigation after the
frontier/readout result. No production RTL change is planned.

## Proposed contribution and claim boundary

A protocol-emulator capability report can distinguish a failed program from a
response deadline that **no immutable downloadable program on this chip** can
satisfy. It supplies a small set of external input histories, a check against
the actual RTL with shared symbolic program memory, and an executable program
that meets the first demonstrated feasible deadline.

This is a proposed engineering specialization, not a new theory of synthesis,
information flow, or lower bounds. The closest source audit must explicitly
compare ordinary bounded synthesis and unrealizability certificates. Passing
the experiment alone will not establish originality or competition selection.

## Fixed smallest experiment

Use the unchanged `src/programmable_output.v` instruction decoder and state
updates. Four copies receive the four assignments of two fresh input pins.
A response pin must equal their XOR and be actively driven. All copies have
the same arbitrary initial execution state and the same arbitrary immutable
64-by-16 program image. Host controls are equal and inactive. No copy may be
initialized with knowledge of its future input assignment.

Let e0 be the first core edge that captures the new input assignment into the
first synchronizer stage. e1 updates the second stage. Instructions at e2 can
first consume it. The hypothesis is that no program satisfies all four XOR
obligations through e3, but a reachable, public-host-loaded program satisfies
all four at e4. This is an armed response slot with a shared capture edge,
not an optimal arbitrary-arrival SPI service-rate claim.

A two-history sample-to-output proof is a control: no output difference through
e2, with a conditional reply attainable at e3. A fixed pair cannot by itself
establish the two-bit XOR decision bound because a program can inspect the
particular bit that distinguishes that pair.

## Comparators, falsifiers and acceptance

1. Run an ordinary bounded SAT check over coupled copies of the existing RTL.
   Unsatisfiability at the proposed too-early deadline is the lower bound;
   a timeout is inconclusive. Store the exact generated harness and tool/source
   identities. Do not call solver logs a separately checked proof artifact.
2. Try the immediately later boundary as a non-vacuity control. Replay a
   concrete achieving program from reset through public loader pins; observe
   output enable as well as value. Check several phases in the stated capture
   cell and all four input assignments. This finite phase sample does not
   establish analog or metastability behavior.
3. Compare with ordinary dependency/decision-depth reasoning and generic
   bounded program synthesis. If those supply the entire mechanism, claim no
   new formal algorithm. Assess whether an implemented exact-RTL capability
   report adds a useful, distinctly scoped engineering result over our
   existing single-program timing checker.
4. Reject the claimed bound if any valid firmware counterexample meets the
   earlier deadline. Reject tightness if public replay cannot attain e4.
   Reject practical scope if the demonstration needs hidden future inputs,
   an unreachable prepared state, or an unacknowledged synchronization model.
5. Stop after this small experiment and source audit. Do not add hardware or
   expand into general synthesis to manufacture novelty.

The experiment excludes pad delays, metastability, variable synchronizer
latency, continuous phase guarantees, external host assistance during the slot,
and arbitrary protocol arrival. A lower bound with arbitrary common state is
stronger than one over reachable states; feasibility still requires a reachable
achiever. Existing source and unrelated work must remain unchanged.
