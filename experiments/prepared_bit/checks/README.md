# Independent edge-shift checks

The core can issue one prepared output per observed edge, then must observe the opposite level again before it can issue another. The transition proof applies all 32 encodings to arbitrary, binary pre-clock states of the materialized candidate with the full instruction memory. It checks the selected pin and value, preservation of other output bits and directions, one-bit TX shift, one-word PC increment, and arming behavior both before and after an accepted event. Reset, clear, disable, STOP, START and a new execution fault clear the arm. A watchdog or invalid fetch releases the pins before an otherwise pending transfer can run.

A separate inductive step establishes the arm invariant. An armed core must be running on a valid, unpaused edge instruction with no outstanding delay. The transition proof establishes that reset clears the arm. The invariant step proves that every subsequent clock preserves it. A held active level consequently cannot consume two consecutive prepared instructions.

The legacy miter gives the release and candidate equal architectural prestate and arbitrary identical external inputs. The candidate's added arm bit has no equality constraint. Only a cycle actually dispatching one of the 32 new instruction encodings is excluded. Yosys proves next-state equality of every old register (including program validity and both synchronizer stages), readback, fetch address and SRAM write enable. The miter supplies both cores with the same arbitrary SRAM read word and checks the identical write contract. With equal write enable/address/data and fetch address, initially equal memories remain equal. In the full cores, reset invalidates all words and equal effective contents are established by ordinary loading. The proof covers old instructions, reserved traps and control cycles.

Three controls intentionally change the candidate to launch without arming, preserve a stale arm at fault, or shift the wrong bit for a legacy instruction. Yosys found a counterexample in each case. A separate Icarus simulation loads and starts each operand combination, presents the selected level at entry, then transmits eight alternating bits on adjacent prepared instructions at 200 ns high and low. All 256 edges produced the expected output and the correct pause boundary. The test drives input and output core ports independently, including the eight encodings with equal source and destination. Physical pad operation depends on routing and ownership.

Run from the repository root with Python 3.9+, Git, Yosys and Icarus Verilog.

```sh
python3 -B experiments/prepared_bit/checks/check.py --output build/edge-proof
```

The program accepts explicit `--yosys`, `--iverilog` and `--vvp` paths. Each proof writes its instrumented Verilog, Yosys script and log. [Verified run](reference.json)

## Reviewing the routed bounds

`review_paths.py` checks the two physical flip-flops against the actual routed netlist. It matches the startpoint, endpoint, D, CLK and Q in the expanded OpenSTA reports and reconstructs the total from the arrival/required rows. It reads the selected implementation's count of internal register intervals independently of the reported slack.

```sh
python3 -B experiments/prepared_bit/checks/review_paths.py \
  path/to/sta-reports path/to/final/nl/tt_um_stephen_ebert_flex.nl.v \
  --implementation prepared --matrix path/to/phase-matrix
```

With `--matrix`, the checker reconstructs each phase from the external clock timestamp in the pin trace. Each of the 25 pulse positions must occur at all 25 phases in every corner. The checker compares the 100 ns sample and the later low-phase sample with the alternating word, then checks the latest observed transition against the separately calculated path bound. The trace covers one 25-clock A/128 frame pattern across 25 repetitions. The channel-switching Linux experiment uses a separate program.

For build 4, the slow-corner check below also samples at a quarter, a half and three quarters of a nanosecond between neighboring original phases. It runs the 23-word alternating pattern at all 25 pulse positions on each grid. The second command binds the extra 1,875 samples to the final netlist, SDF and timing audit. Use a fresh output directory and the same standard-cell models and simulator as the original matrix.

```sh
python3 -B experiments/prepared_bit/checks/fractional_phases.py build/edge-quarter-ns \
  --attempt "$attempt" --models "$models"
python3 -B experiments/prepared_bit/checks/fractional_phases.py build/edge-quarter-ns \
  --attempt "$attempt" --verify-final "$path_budget"
```

To qualify a build for the 100 ns sensor deadline, run the final verifier in strict mode.
It checks all 3,750 pin samples at the deadline and during the following low phase.
It also requires the unrestricted input-to-output bound to stay below 100 ns in each corner.

```sh
python3 -B experiments/prepared_bit/verify_result.py --identified \
  --attempt "$attempt" --matrix "$matrix" --path-budget "$path_budget" \
  --require-100ns build/edge-quarter-ns --output build/sensor-qualification.json
```

The modeled path runs from external SCK through UIO0 to engine 0's first input synchronizer, then from the engine 0 P1 output register through UIO1 to external DOUT. The release consumes three internal register intervals after the first capture, the candidate two. An arbitrary input phase adds up to a further 25 ns. Each endpoint contributes the clock period plus its arrival time minus its required time. These two terms include external allowances, clock tree effects, library timing, uncertainty and derating. The three calibrated release results reconstructed from the 6×4 routed logs were 121.93007, 122.66591 and 124.01288 ns at the fast, typical and slow Liberty corners, respectively.

The asynchronous calculator applies when the firmware has reached the prepared instruction, observed the opposite level and has its data loaded. Output enable and the route must remain stable. The complete candidate route must independently close internal setup and hold at all claimed corners. These calculations use nominal extracted RC and the stated libraries. They bound synchronous timing under the assumed capture model. Metastability and physical board propagation beyond the supplied I/O allowance remain outside it. A bound exceeding 100 ns alone cannot establish a missed sample; the separate pin-level experiment supplies an example of a miss.
