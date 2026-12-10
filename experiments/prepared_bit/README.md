# Launch a prepared bit on a clock edge

Buscraft's production engine can wait for an external clock and then shift a bit onto a pin. Those are separate instructions. At 40 MHz their separation costs 25 ns. An HX711 sensor replacement has at most 100 ns from the reader's rising clock edge to valid data. That budget includes the trip from the reader to Buscraft and back. [HX711 timing diagram, page 5](https://cdn.sparkfun.com/assets/b/f/5/a/e/hx711F_EN.pdf)

The [experiment results](RESULTS.md) follow a Linux application through a channel switch, then compare both implementations against a faster reader.

The experiment joins the wait and shift. Firmware loads the transmit register, then specifies a clock pin, an edge and a destination pin. The engine must see the opposite synchronized clock level before accepting the requested level. It writes the low transmit bit, shifts once and continues. A clock already active when the instruction starts cannot consume a bit. The two input synchronizer stages, output register, pad ownership and watchdog still apply. The instruction does not sample an edge that occurred before it was armed.

The assembler exposes the 32 encodings at `0x8100` through `0x811f` as `edge_shift(src, level, dst)` under the `edge-shift-v1` instruction set. The initial timing comparison used the same loader on both circuits. The subsequent 8×4 build advertises support in its loader. Build 4 reports ISA 3 and feature bit `0x0020`. The released build 3 cannot execute these words.

## Try the identified build

Run this from the repository root with Python, Git, Icarus Verilog and VVP on the path. Use a fresh output directory. The test builds both RTL variants and uses the production assembler and verified uploader to talk to the loader pins.

```sh
python3 -B experiments/prepared_bit/verify_upload.py build/edge-shift-upload
```

On build 4 the test reads back all 128 program slots, starts the HX711 program and checks four conversions without reloading. On build 3 it checks every command sent during a refused upload and confirms that the old program keeps driving its pin.

- [Recorded result](identified-upload.json)
- [Firmware and upload example](../hx711_linux/README.md)

## Run the functional comparison

Run this from the repository root with Python 3.9+, Git, Icarus Verilog and VVP on the path.

```sh
python3 -B experiments/prepared_bit/run.py build/prepared-bit-spi
```

The SPI mode 3 reader checks that MISO holds its previous value until the falling clock edge, takes the new value by the rising sampling edge and releases on completed chip-select transfers. The 100 ns comparison point makes the two designs comparable with the HX711 experiment. SPI devices have their own timing requirements. A second run uses fixed 100 ns high and low periods, giving a 5 MHz SPI clock inside each frame. It decodes the actual byte from the rising sampling edge at 25 different starting phases and records every corrupt frame. A production-firmware control moves MISO earlier. An ordinary SPI reader accepts those bytes at all 25 phases. The extra instruction buys precise launch timing when emulating a device whose previous data must remain valid. It does not qualify chip-select abort recovery for the new instruction. The control bench exercises STOP, disable, watchdog expiry and unused encodings.

The [sensor fixtures](../hx711_timing/README.md) exercise both directions of the protocol. The [Linux experiment](../hx711_linux/README.md) tests what an application receives when it changes channels.

## Replay a routed implementation

The [local 8×4 layout workflow](../qualification_8x4/README.md) produces the netlist, three SDF files, nominal SPEF, timing constraints and physical audit. Set `attempt` to the directory for one implementation, `models` to the PDK standard-cell Verilog directory and `lib_dir` to the matching Liberty directory. Use a fresh output directory each time.

For build 4, use `--identified` on the matrix, path-budget and final verification commands below. This selects the new instruction and checks the exact loader used in the [upload test](identified-upload.json). For the earlier routed prototype, pass `--prepared` to the matrix and path-budget commands and omit the revision flag from final verification.

```sh
python3 -B experiments/prepared_bit/matrix.py build/edge-replays \
  --attempt "$attempt" --models "$models" --jobs 2
python3 -B experiments/prepared_bit/path_budget.py build/edge-path-budget \
  --final "$attempt/run/final" --lib-dir "$lib_dir" --image "$image" \
  --audit "$attempt/audit.json"
```

After running the layout workflow's gate and precheck commands, check the pin traces, propagation files, gate results and endpoint timing against the same final circuit. This last command detects the implementation from its receipts.

```sh
python3 -B experiments/prepared_bit/verify_result.py \
  --attempt "$attempt" --matrix build/edge-replays \
  --path-budget build/edge-path-budget --output build/edge-verified.json
```

The HX711 fixture tests 25 phases at each of 25 pulse positions against an alternating word. The last pulse switches the target back to busy. It checks values both at 100 ns and late in the low phase, where Linux samples. The short interconversion interval keeps netlist simulations practical. The Linux run uses the longer firmware interval. A functional gate replay includes synthetic 10 ns input and 10 ns output delays. The propagation replay additionally loads that corner's SDF with Icarus interconnect support and the maximum field of each delay triplet. Icarus does not enforce the SDF timing checks. The runner counts its unsupported sections, retains compiler limitations and rejects other annotation diagnostics. Setup and hold are assessed separately with OpenSTA.

For the timing bound let `T = 25 ns`. An asynchronous edge arriving just outside the capture window may wait up to a whole clock for the first synchronizer stage. From that capture to the output-register launch, production firmware needs three more clock intervals and the prepared instruction needs two. The capture and launch endpoints have their own delays, clock skew and external allowances. OpenSTA reports those as `T - input_slack` and `T - output_slack`. Adding the two terms to four clock periods for production or three for the candidate gives a conservative bound at each analyzed corner.

This bound applies to the already armed engine, engine 0's default mapping from physical clock pin 0 to data pin 1, stable routing and output ownership, and the registered paths in the audited implementation. It assumes normal synchronizer resolution and closure of the intervening paths. It does not bound metastability or board delays beyond the specified allowances. A bound above a deadline leaves compliance unresolved unless the waveform supplies an actual missed sample.
