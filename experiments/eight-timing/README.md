# Will the eight old programs answer in time?

I kept the eight first hand-ins from the [December 11 trial](../../docs/receive-eight-replay.md), including the DALI program that hit the wall-time limit. I predict **all eight** will meet the timing windows of their original profiles at all three corners. The five native replies run on engine 0. AM230x, DCF77 and RC-6 report on a separate UART pin on engine 3. Each runs by itself. None of the limits here is a new stress deadline.

## What I am committing before the draw

* [The eight primary deadlines](static/README.md) and [17 conditional bounds](landmarks.json). Choose the lowest worst-case route cost across three views for the primary event. Keep the program, UIO 0–3 assignments and engine fixed across views.
* [Numerical predictions](numbers/) for 64 candidate sessions per program. Each has four transactions with the same error or interruption in the same position as in the original draw. Each file is XZ-compressed JSON. Every edge is recorded as [rising clock number, instruction address, 0 for enable or 1 for data, UIO, new level]. The arc key concatenates the last three fields. Add the three offsets in ps to 20000 times the clock number plus 10000 to get the earliest, predicted and latest time at the chip. All values are fixed before the beacon, including edges while output is disabled.
* The [interpreter](forecast.py) starts at the first instruction after START. It counts the loader frames to find the first shared memory slot. The host inputs change near a falling clock edge and are first sampled on the next rise. I compared its cycle predictions to the **old** functional RTL recordings and checked the new candidate forecasts against the profile rules. No new scored gate run precedes the draw.
* The nominal prediction uses the same delay arcs that go into simulation. The early and late limits use the separate OpenSTA route table and depend on the predicted execution clock. The instruction interval calculation in [static](static/) is a separate check that allows different paths and SRAM slots. None of these tests measures physical I/O or metastability.

## One draw

Use the private GitHub branch creation activity for `refs/heads/codex/eight-timing-20261222`. Take the first quicknet round scheduled at least 120 seconds after that server timestamp. No redraw. Require agreement from api.drand.sh and api2.drand.sh and check the signature and adjacent-round rejection. Only the public round number goes to the mirrors.

[draw.py](draw.py) hashes the signature, then derives six schedule bits and twelve phase bits separately for each role. [forecast.py](forecast.py) defines each candidate seed. The choice is hidden until the draw. The 64 schedules themselves are public to anyone with this checkout. This is a selection from a fixed pool, not a claim about every possible payload.

Keep the original idle cycles. Launch the peer 7.952–12.047 ns after a falling reference edge in 1 ps steps. Allow 10 ns to the chip and 10 ns back. All active host edges thus arrive within 2.048 ns of the following falling edge, outside the input apertures on the selected routes. Run the same session at fast, typical and slow with max delay tuples and nominal RC. No shortening, CPU wall-time score, resetting between transactions or tuning a phase after the draw.

## Score

Each complete run requires full image readback, the original peer trace, the [clock-wire guard](../wire-delay/), clean status and no simultaneous drive. Require the exact sequence of data and direction changes on the mapped pins with no missing or additional edges. Report early and late violations of each predicted time window separately, and report the signed error of the nominal prediction. Time windows, not exact equality to the nominal delay, determine the score.

Measure each applicable landmark from its profile origin to the change as seen by the peer. For blocks of repeated bits with no change, check the original sampling windows instead. Compare each measured landmark to the corresponding per-corner upper limit. Apply the original native pin checks or diagnostic input field and UART checks, with the changed-answer and missing-reply controls. The original external sigrok input audit is optional and separate. Keep the three report windows distinct from device replies.

A program passes only if all three runs pass these checks. A failed or incomplete simulation is reported separately. Retry infrastructure faults only with the same sealed inputs, keep every failed attempt and describe any corrections. Never count a missing result as a pass. Report all eight even if one fails.

## Repeat the checks

Use Python 3.11+ and a checkout with access to the trial commit. The same repository has both branches. The input generator imports the trial from a fresh extraction. For beacon verification install py-ecc 8.0.0 in your Python environment. From the repository root, with a fresh directory in WORK, run

~~~sh
F=experiments/eight-timing
mkdir "$WORK/archive"
git archive 538e86d8076953efbfbc3d8b3f10745e677612b7 | tar -x -C "$WORK/archive"
python3 -B "$F/static/landmarks.py" --repo . --trial "$WORK/archive/experiments/build7/receive_eight" > "$WORK/landmarks.json"
cmp "$F/landmarks.json" "$WORK/landmarks.json"
python3 -B "$F/forecast.py" --repo . --archive "$WORK/archive" --out "$WORK/numbers"
python3 -B "$F/preflight.py" --archive "$WORK/archive"
~~~

Compare the decompressed JSON for each program. The preflight tests the nominal model at the two extreme launch phases. It does not inspect any new gate observations. To run the gates, [prepare the model](fixture/README.md) and supply the verified draw receipt.

~~~sh
python3 -B "$F/draw.py" --receipt "$RECEIPT"
python3 -B "$F/run.py" --receipt "$RECEIPT" --archive "$WORK/archive" \
  --compiled "$MODELS" --work "$WORK/captures" --out "$WORK/results"
~~~

Omit the compiled model option to grade saved captures. Use a fresh output directory for scores. All simulations use the unchanged submitted netlist with behavioral SRAM, not a new synthesis run.
