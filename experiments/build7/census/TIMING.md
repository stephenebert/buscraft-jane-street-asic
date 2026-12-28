# Propagation delays on four examples

The [12 recordings](../../../results/build7/census/timing/) cover one input per program at the fast, typical and slow corners. The 50 MHz loader read back each image and started engine 0 once per simulation. These checks are additional to the functional draw.

| Program | Input | What survived in all three simulations |
|---|---|---|
| PXX1 | Third packed body | 162 symbols, two stuffed zeros, checksum 0D76. Low pulses measured 7,999.70–7,999.86 ns. Each measurable falling-edge interval was 16 or 24 µs to picosecond resolution. |
| USB low speed | DATA0, byte 9B | 59 individual data and enable transitions. The decoder recovered the requested packet, including CRC16 and EOP. |
| WS281x | Green AD | 50 transitions. The decoder reported pixel 12AD34 and reset. |
| I²S transmitter | Left byte F3 | 148 transitions. The decoder reported left 0000F300 and right 00000000 twice. The separate receiver fault experiment used functional gates. |

The original conversion tried to record every bus state on a 1 ns grid. It rejected changes to different wires within one sample. Those transitions remain in the raw picosecond files. The [receiver](receiver.py) first compares the order, polarity and number of transitions **on each wire**, including output enables, against the unscaled functional recording. Every edge must arrive within one clock. For these three transmitters delays ranged from 1.77 to 5.64 ns. The largest separation between changes launched together was 0.90 ns on I²S. A synthetic extra transition between samples fails the raw check.

The outside decoder then samples the settled bus every 20 ns starting at capture time zero. No sample phase was optimized per corner. All nine sampled traces decoded and rejected the other payload. This models one digital observer. It does not establish electrical USB compliance, immunity to transients or a margin for every possible sampling phase. PXX1 uses a separate pulse checker directly on the full-resolution recording.

The SHA-256 of the [input list](../../../results/build7/census/delay-inputs.json) matches the hash in the [HX711 timing record](../../../results/build7/hx711-sdf.json). Each adapted SDF retains 62,854 interconnect and 87,969 cell paths. Icarus ignores 3,044 timing-check sections in each run. The [existing adapter](../../build6/bench/views.py) removes the five unsupported macro timing-check sections. These runs model propagation only. Static timing and physical checks are separate.

## Rebuild the delay views

From the root of [`buscraft-review-50mhz-r2`](../../../docs/current-release.md#check-the-tagged-checkout), set B7_PHYSICAL to the verified physical ZIP and prepare the [external decoder image](external/README.md). The first command checks the hosted files, restores the local DATE header on temporary copies, and requires the original and adapted hashes to match. It never rewrites the release. Use Icarus with interconnect support and fresh directories.

~~~sh
python3 -B -m experiments.build7.census.views build/census-views
python3 -B -m experiments.build7.census.timing --views build/census-views --out build/census-timing pxx1 usb_signalling rgb_led_ws281x i2s
~~~
