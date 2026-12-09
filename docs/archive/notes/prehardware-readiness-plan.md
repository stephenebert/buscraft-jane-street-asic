# Pre-hardware readiness check after external review

September 28, 2026. This is a focused response to the Claude review, before
new measurements. Preserve the existing ASIC, FPGA profile, firmware, frozen
experiments and prior results. No device discovery, programming, purchase,
seller contact or SSH is part of this work.

The remaining technical question is how to use the ASIC's synchronous internal
reset and immediate output masking safely. Review actual current Tiny Tapeout
CMOS5L and board sources, distinguishing future shuttle assumptions from facts.
Do not infer a circuit defect solely from the absence of an on-chip reset-release
synchronizer, or infer analog safety solely from RTL simulation.

Define an explicit startup/reset contract that an external controller can meet:
quiesce request and command/data, assert reset across multiple clock edges,
park the core clock low before changing reset/enable, allow settling, resume
the clock, then perform checked host transactions. Establish the limits of that
contract and the separate already-qualified FPGA reset path. If current
hardware cannot support the required contract, retain that as a blocker or
make a separately tested design change; do not silently assume compatibility.

Add a small public-pin digital experiment against the actual frozen ASIC RTL.
Exercise reset/disable during a retained bus hold, output masking with the clock
stopped, release into idle and program loading/START after reset. Include a pulse
that misses all clock edges to distinguish temporary masking from durable reset.
Demonstrate reload of distinct programs in the same design. Use multiple reset
phases and deliberate failure controls. Where the local mapped-netlist runtime
is available, replay the same public-pin obligations with zero-delay gate
simulation; identify that limitation. Preserve all failed exploratory outputs.

Pass only if the declared safe sequence meets the observed pin obligations and
the negative controls distinguish the unsafe/mutated behavior. These tests do
not model metastability, continuous phase coverage, power-up analog behavior or
pad delay. They cannot certify an asynchronous reset source or a future shuttle.

Audit the practical bench sequence: exact revision and soldered headers before
purchase, accessible signal isolation, separately verified power, SRAM loading,
calibration/reprogramming, one-shot acquisition and shutdown. Write a concise
operator checklist. Board photos, continuity, actual voltage and timing remain
physical gates rather than invented successful checks.

Verify source and kit hashes, preserve prior evidence, and record remaining
uncertainties with their consequence. Then ask Claude Desktop to critique the
updated evidence and explicit operating contract. Treat that feedback as a
second opinion; check its premises before changing the design or acceptance
rules. Completion means the bounded preparation work is done, not a promise
of surprise-free hardware or selection by the competition.
