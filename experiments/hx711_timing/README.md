# HX711 peripheral timing at 40 MHz

An HX711 puts each conversion bit on DOUT within 100 ns of the corresponding PD_SCK rising edge. A driver can sample that bit after the falling edge. The release program waits for the synchronized rising clock and then shifts its next bit onto DOUT. The experimental instruction combines the edge observation and shift on the same core clock. The two targets answer the same external controller.

- [Avia Semiconductor HX711 v2, pages 4–5](https://cdn.sparkfun.com/assets/b/f/5/a/e/hx711F_EN.pdf)
- [Linux HX711 driver](https://github.com/torvalds/linux/blob/50bdc4d44110acb5f45670227b16b9fbbaf08527/drivers/iio/adc/hx711.c)

## Public-pin timing

The external controller drives 200 ns clock highs and at least 200 ns lows. It samples DOUT at 100 ns after each rise, and again 190 ns after the fall. The configured timing allowance is 40% of the 25 ns system clock, or 10 ns each way. The fixture can insert that delay between the controller and the chip in each direction. These are digital RTL measurements using specified delay values. Pad, package, cell and metastability behavior require separate evidence. [Design configuration](../../src/config.json)

| Applied delays | Release WAIT + SHIFT | Combined edge and shift |
|---|---:|---:|
| No added delay, one alternating frame | 75.999–99.999 ns, 0/25 late | 50.999–74.999 ns, 0/25 late |
| 5 ns in and 5 ns out, one alternating frame | 85.999–109.999 ns, 10/25 late | 60.999–84.999 ns, 0/25 late |
| 10 ns in and 10 ns out, 25 alternating frames | 95.999–119.999 ns, 500/625 late | 70.999–94.999 ns, 0/625 late |

The 25-frame run covers 25 different clock phases at every bit position. Each external rising edge occurs 0.001 ns after one of the 25 integer-nanosecond phase offsets. Every pulse changes DOUT, including the 25th pulse that marks the next conversion busy. Those 25 busy transitions alone cover the same latency ranges. The late low-phase sample was correct throughout both design-budget sweeps. The full channel-selection logic, programmed with the alternating A/128 value, independently reproduced both design-budget outcomes. A separate three-frame run retains the full approximately 12.5 ms conversion intervals and exercises repeated adjacent bits. The short images only accelerate the time between conversions.

On the release core, an asynchronous input passes through two registers. WAIT and conditional branches inspect the second register. A separate instruction changes the output. Removing loop overhead cannot combine those last two operations. A firmware control preloads the following bit during the clock's low phase. It delivered the right value at every 100 ns check but corrupted 23 of 25 late reads. Another control inserts a wait after the rising edge and misses 24 of 25 deadlines.

- [Release core](../../src/flex_core.v)
- [Experimental instruction](../prepared_bit/edge_shift.patch)

## Firmware roles

| Role | Release words | Behavior |
|---|---:|---|
| Controller and UART bridge | 60 | P0 drives PD_SCK, P1 observes DOUT, P2 sends three raw big-endian bytes per conversion at nominal 115200 baud. Separate programs select the next gain using 25, 26 or 27 clocks. |
| Scripted target | 78 | P0 observes PD_SCK and P1 drives DOUT. Returns three scripted 24-bit conversions with full busy intervals. A one-frame accelerated image uses 26 words on the release and 23 with the experimental instruction. |
| Channel-selecting target | 85 | One image returns a different programmed value for A/128, B/32 and A/64. Pulse 25 asserts busy, pulse 26 selects B/32, and pulse 27 selects A/64 for the **next** conversion. The accelerated release and experimental images use 79 and 70 words. |

The controller decoded six samples at each gain setting for peer data delays of 0, 49 and 100 ns, including both saturation endpoints. A separate UART monitor checked all 162 bytes across nine runs. Two controls change the gain image or flip one wire bit. A paired fixture places the reader and scripted target on the same release chip with disjoint output ownership and shared clock and data pads. The UART monitor recovered three samples and counted 75 clocks after host configuration ended.

The channel test starts on A/128 and requests A/128, B/32, B/32, A/64, then A/128 for subsequent conversions. Its values are `0x123456`, `0xe1c387` and `0x5321c7` for the three selections, respectively. It samples just before the following clock rise with 200 ns or 2.5 µs high and low intervals. The target uses a roughly 12.75 µs window for each additional gain pulse. A 12 µs trailing low interval passed and a 15 µs interval produced the wrong subsequent channel. The full image models a nominal 80 Hz interval. The accelerated channel image becomes ready approximately 30 µs after the final pulse. The target supplies scripted digital results. It omits power-down and analog settling after gain or channel changes. Avia specifies 50 ms settling at the high sample rate and 400 ms at the low rate. [Avia Semiconductor HX711 v2, table 2](https://cdn.sparkfun.com/assets/b/f/5/a/e/hx711F_EN.pdf)

## Reproduction

From the repository root with Python 3.9+, Git, `iverilog` and `vvp` on PATH, use a fresh output directory.

```sh
python3 -B experiments/hx711_timing/run.py --output build/hx711-timing
```

Explicit simulator paths can be passed through `--iverilog` and `--vvp`. The runner writes firmware images, compact CSV pin observations, per-case logs and a JSON receipt with source and image hashes. It checks each expected failure and verifies agreement between the CSV samples and the timing summaries. [Reference receipt](reference.json)

For a standalone compact timing fixture, generate a one-frame image and compile the target testbench. This release image occupies 26 words.

```sh
python3 -B -m experiments.hx711_timing.firmware target build/hx711-timing/quick.hex --fast --one-frame
iverilog -g2012 -I experiments/hx711_timing -s hx711_target_fixture \
  -o build/hx711-timing/quick.vvp \
  src/flex_top.v src/flex_loader.v src/flex_core.v experiments/hx711_timing/target_tb.v
vvp build/hx711-timing/quick.vvp +HEX=build/hx711-timing/quick.hex +WORDS=26 +FRAMES=1
```

Use `+FRAMES=25 +REPEAT_WORD` to sweep all phases for each data and busy bit. `+CSV=path` saves the external pin samples. The testbench parameters `INPUT_DELAY_NS` and `OUTPUT_DELAY_NS` add the two external delays. The program entry point also accepts `--prepared` for use with the separate experimental core and prints the resulting word count.
