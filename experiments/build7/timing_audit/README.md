# Where the HX711 response time comes from

At 50 MHz, the slow view gives **86.237 ns** from the reader’s rising clock edge to valid data under the assumptions below. I checked which three registers carry the event, when their outputs change and whether each stage meets its timing constraints. [The result](result.json) records the exact endpoint names, setup and hold slacks and hashes.

| Library view | Input setup slack (ns) | Output setup slack (ns) | Bound (ns) | If capture slips one cycle (ns) |
| --- | ---: | ---: | ---: | ---: |
| Fast | 9.581144 | 7.550616 | 82.868240 | 102.868240 |
| Typical | 9.436808 | 6.475944 | 84.087248 | 104.087248 |
| Slow | 9.181021 | 4.582443 | 86.236536 | 106.236536 |

## Follow one bit

[The audit](audit.py) reads the hosted qualification archive inside the [physical package](../../../docs/current-release.md#physical-implementation). It finds the unique flip-flop driving each named Q net in the routed Verilog. The register numbers below are outputs of that search. The archived timing report supplies the cross-check.

| Stage | From | To |
| --- | --- | --- |
| Input | `uio_in[0]` | Engine 0 `input_meta[0]` at `_36806_` |
| Synchronize | `_36806_` | Engine 0 `input_sync[0]` at `_36810_` |
| Commit the prepared bit | `_36810_` | Engine 0 `pins[1]` at `_36212_` |
| Output | `_36212_` | `uio_out[1]` |

[The functional gate test](latency.sv) loads six instructions through the public loader and checks the route by readback. It raises input 0 while `EDGE_SHIFT` is armed. The first rising core clock captures the input. The next clock transfers it to the second synchronizer stage. One clock later the data latch and output change together in the zero-delay model. All eight alternating output transitions matched. Probing the neighboring `pins[2]` register instead made the check fail. This run observes the internal Q pins to check their identity and cycle count. It uses behavioral SRAM models and measures no propagation delay.

OpenSTA separately checks the four segments above with propagated clocks. All 24 checks passed across setup and hold and three library views. Each registered stage must meet a single cycle. A direct combinational constraint across three registers would miss that requirement. The two internal slacks never reduce the response budget.

## Calculate the deadline

Take up to one 20 ns clock for phase and two clocks from capture to output commit. Each external segment costs one period less its own setup slack. For the slow view this gives

```text
3 × 20 + (20 − 9.181021) + (20 − 4.582443) = 86.236536 ns
```

The additional screen changes the hosted 8 ns I/O constraints to **10 ns each way**. This reserves time outside the design boundary for the reader-to-input and output-to-reader paths, including pads and wiring. Both allowances are already in the reported slacks. They are assumptions for testing a prospective installation. No board delay has been measured. All views use the same nominal extracted interconnect. The fast logic and SRAM libraries use −40 °C and −55 °C respectively.

The bound assumes a stable route, a prepared bit, an armed engine and capture on the expected clock. A single extra capture cycle exceeds 100 ns in every view. These checks do not estimate metastability probability, characterize silicon or cover arbitrary firmware.

## Repeat the audit

From the repository root, use Python 3, Icarus Verilog with `vvp` and a running Docker engine. I used Icarus 14 development build `5591c2dde` and OpenSTA 2.7.0. The script expects the Linux ARM64 LibreLane image identified in [the result](result.json) to be available locally. It disables network access and image pulls. On other platforms supply a compatible local image with `--image`. A different image identity will appear in the output.

```sh
python3 -B experiments/build7/timing_audit/audit.py Buscraft-physical.zip > timing.json
diff -u experiments/build7/timing_audit/result.json timing.json
```

The script pins the nested qualification ZIP by SHA-256, rebuilds the screen from the hosted constraints and checks it byte for byte against the archived screen. It reruns OpenSTA on the hosted netlist, cell libraries and nominal SPEF, checks the full-chip setup and hold signs, and compares both external slacks and the resulting bound to the archived values. A mismatch stops the run.
