# Will the next bit be there in time?

Freeze the two positive exchange generators, assembled firmware, timing paths,
selection rule, predictions, scoring code and compiled benches before running
the new designs. This is a local timestamp and hash, with no outside witness.
Keep all failures. If the fixture breaks, archive the failed attempt, explain
the repair and preserve the predictions and all requests. SPI and the packed
branch are retrospective controls, outside the prospective results.

Use logical clock 0 on UIO2, data 1 on UIO3, host input 2 on UIO4 and select
3 on UIO5. Rank the engines by the largest conditional static screen across
the three timing views, ties by engine. Take the first and last for both new
targets. The checker assumes the indicated PC is waiting for the right input,
a valid armed state where required, a ready bit, clean bounded capture,
continuous output enable and no other writer. It checks an interval, not the
correctness of the protocol or metastability. Test those assumptions with
full pin transactions on real firmware in simulation.

For each of slow, typical and fast max tuples, run both programs and both
engines after separate resets. Use native adapted SDF with 1 ns annotation
scope, 1 ps pin timestamps, 10 ns each external way and 20 ns core. Expect
3,044 skipped timing-check blocks per view. Five SRAM timing-check sections
were removed in adaptation. This is a propagation model. Also replay the slow
stimuli on RTL and functional gates. All routes and program words must read
back. No loader changes during a case. See fresh/targets for protocol scope.

Run six pairs of alternating bytes. For each of bits 2–8 require the correct
prior and final driven value and exactly one change in between. Check bit 1,
the remaining scans, dummy and specified releases functionally. The delay
prediction excludes the first bit, where enable or a preceding dummy matters.
Use 20 coarse phases and 11 offsets around each predicted crossover, in ps
relative to the falling core edge. For a given view and program use identical
phases on both engines, 42 per polarity. Shift launch and sample together
within ±10 ns. The first launch is unchanged. The two half-periods are nominal
apart from this controlled phase modulation. This grid is deterministic, chosen
to discriminate the timing models. It is neither blind nor an error rate.

Separately check the normal sampling times of 1 µs and 500 ns, lab budgets of
90 and 110 ns, and artificial stress thresholds 89 and 109 ns for JTAG and
Microwire respectively. Equality passes. A positive conditional static margin
predicts no misses. A negative one leaves the decision open. The second,
nominal model predicts every transition and stress outcome including misses.
Predictions include the phase where an extra capture cycle starts, the
all-phase supremum and the maximum on the grid. Flag every point discrepancy,
every early or late misclassification, any static overshoot, any peak more
than 2 ns inside the bound and any failure of strict E0 before E3 ordering.
Check that observed jumps bracket the predicted crossover. No averaging away
a missed clock, no threshold changes. See predictions/*.json for exact values.
