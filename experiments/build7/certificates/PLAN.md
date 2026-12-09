# Timing study scope

Keep the hosted Build 7 layout and firmware unchanged. Start with the HX711
edge response and SPI clock and reply paths, then cover named intervals in
the other timed examples in the first table. Measure between instruction
commit edges. Include every starting SRAM phase and every unconstrained
branch. Refuse to bound a path if a wait, loop or stop can prevent its end.
State the entry condition and each assumed branch alongside its result.

Use the archived setup slacks for conservative time allowances. Keep sampled
gate delays separate from the calculation. Compare like intervals only and
report uncovered deadlines. Reject altered evidence, images and claimed
bounds. No new routing, hardware changes, bench or silicon claims.
