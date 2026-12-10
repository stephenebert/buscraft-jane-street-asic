# Which HX711 channel did the application read?

The logger requests A, A, B, B, A from a simulated HX711 load-cell ADC. Switching channels takes an extra conversion. The first word shifted out during a change still belongs to the old channel. A successful Linux read alone cannot tell the developer whether the peripheral returned the right word or whether the application applied the right scale.

Buscraft supplies distinguishable readings for both channels from one firmware upload. In four arm64 Linux boots, an independent checker decoded the GPIO traffic and matched each returned word to the application. Deliberately giving B the same word as A made both B reads fail that check, even though all five Linux reads succeeded. A second application check found a fourfold display error when the logger kept A's scale across a switch. The B word produced −3.044 mV with the cached scale and −12.177 mV with the scale read after switching. These are digital fixture values. The fixture models conversion and gain selection and shortens the post-switch settling interval. [Linux recordings, driver revision and reproduction](../hx711_linux/README.md)

## Why try a new instruction?

The current 40 MHz circuit handles those 2.5 µs Linux half-clocks in firmware. A faster reader has a different requirement. The HX711 timing diagram gives the device 100 ns after a rising edge to make data valid. A reader can sample the same bit late in the following low phase. Moving the next bit early in firmware satisfied the first sample and corrupted 23 of 25 late samples in a directed control.

The prototype lets firmware prepare a bit, choose a clock edge and specify an output pin. The engine changes data when it recognizes that edge. On the behavioral model this saved one 25 ns clock period. With 10 ns of modeled delay each way, the released program missed 500 of 625 sample deadlines and the prototype met all 625. Both preserved data at the late sample using the intended edge-launch sequence.

- [Timing controls and firmware sizes](../hx711_timing/README.md)
- [Instruction encoding and reproduction](README.md)
- [Instruction properties and negative controls](checks/README.md)

## The routed circuit

Each row covers 25 relative clock phases at each of 25 pulse positions. The fixture sampled alternating bits at the reader pin 100 ns after the external edge and checked each bit again late in the low phase. It included 10 ns in each direction outside the design and used the routed interconnect and cell propagation delays for that corner.

| Library corner, nominal extracted RC | Baseline latest transition | Baseline late / 625 | Candidate latest transition | Candidate late / 625 |
|---|---:|---:|---:|---:|
| Fast | 120.652 ns | 525 | 95.723 ns | 0 |
| Typical | 121.478 ns | 550 | 96.592 ns | 0 |
| Slow | 122.908 ns | 575 | 98.042 ns | 0 |

All late low-phase reads returned the expected value. The worst sampled clearance for the candidate was 1.958 ns. The simulator applied SDF propagation delays. It reported unsupported sequential timing-check sections, so setup and hold require the separate static timing analysis.

The first pair used matching `AREA 0` settings. The baseline completed place and route, but two antenna diodes increased one buffer's load count from eight to ten, above its limit of eight. With one extra non-inverting buffer in the baseline layout, all three corners met the fanout rule. The table and figure use that repaired layout. Its slow-corner maximum differed from the first baseline by 0.070 ns. Both missed exactly the same number of deadlines in each corner. The candidate needed no such repair.

Both final circuits passed all 28 physical metric checks, all ten official Tiny Tapeout prechecks and all six functional gate regressions. The candidate's worst setup and hold slack were +1.643 and +0.147 ns at the 25 ns clock constraint. The repaired baseline achieved +1.672 and +0.148 ns. Standard-cell area excluding fill was 589,107 µm² for the candidate and 593,024 µm² for the repaired baseline, in the same 1724.16 µm × 710.64 µm outline. The original baseline mapped to 593,006 µm². These are outcomes for these builds.

- [Baseline observations](baseline-observations.json)
- [Candidate observations](candidate-observations.json)
- [Rebuild and qualification commands](../qualification_8x4/README.md)

To cover arrival times between sampled phases, we also traced the input to the first synchronizer register and the output register to the reader. OpenSTA gives slow-corner upper bounds of 124.332 ns for the repaired baseline and 99.285 ns for the candidate. The candidate's modeled margin is **0.715 ns**, smaller than the sampled clearance. This calculation assumes an armed engine, its default clock-on-P0 and data-on-P1 mapping, normal synchronizer resolution, nominal extracted interconnect and the same 10 ns allowance each way. A change to the mapping or external delay needs its own path check.

- [Calculation and assumptions](README.md)
- [Independent reconstruction](checks/README.md)

![Slow-corner HX711 response for the baseline with its fanout repair and the prepared-bit candidate](hx711-phase-routed.png)

The same instruction worked with a falling edge on SPI mode 3. A 5 MHz reader received the programmed byte at all 25 tested phases on the slow-corner candidate. With the baseline launching after the falling edge, the reader got 23 of 25 bytes wrong. A second baseline program put the next bit on MISO early and delivered all 25 bytes correctly. This is a reason to use the instruction when the emulated peripheral must hold its previous bit until a particular edge. Ordinary SPI transfers that permit earlier output already have a firmware solution.

An isolated checkout of the production revision with the experiment files overlaid reproduced all 29 firmware cases and all 11 waveform files byte for byte. The formal-check and behavioral SPI summaries also matched. Log hashes for the firmware cases differed solely in the absolute path Icarus printed on exit.

## What the loader checks

The production assembler now generates the HX711 program with `edge_shift(src, level, dst)`. On the new 8×4 RTL, the uploader read build 4, ISA 3 and feature bit `0x0020` before writing. It loaded 76 words and verified all 128 slots before start. The simulated reader then selected A at gain 128, B at 32, A at 64 and A at 128. It received `123456`, `e1c387`, `5321c7` and `123456` without another upload.

The same upload on the released build 3 stopped after six read-only identity queries. The program already running on that engine kept its output high.

- [Pin-level test and reproduction](README.md#try-the-identified-build)
- [Recorded commands, outputs and RTL hashes](identified-upload.json)

## Does build 4 meet the 100 ns deadline?

Yes, on the repaired 8×4 layout with engine 0 already armed, UIO0 as the clock and UIO1 as data. The reader has 100 ns to see the bit. The first build-4 layout missed that budget in static timing even though every simulated read succeeded. On the original output branch, the data passed through a delay cell and a buffer that also served seven other loads. We connected the output mux directly to the same register and used a stronger NOR gate on the way to UIO1. The seven other loads kept their original connections.

| Routed result | Fast | Typical | Slow |
|---|---:|---:|---:|
| First layout, upper bound across clock phases | 97.534 ns | 98.616 ns | 100.514 ns |
| Repaired layout, upper bound across clock phases | 97.074 ns | 97.903 ns | 99.395 ns |
| Repaired layout, latest transition on the whole-nanosecond grid | 95.425 ns | 96.086 ns | 97.347 ns |

With the additional quarter-nanosecond phase offsets at the slow corner, the latest transition was 97.847 ns. All 3,750 bits were correct at 100 ns and again late in the low phase. The conservative budget leaves 0.605 ns at the slow corner with 10 ns allowed in each direction outside the design. It assumes normal synchronizer resolution. Both builds used the same RTL, 25 ns clock, constraints, sensor firmware and external pin mapping.

The repaired layout passed 28 physical checks, ten Tiny Tapeout prechecks and six functional gate regressions. The worst internal setup and hold slacks were +1.444 ns and +0.142 ns. The sensor replay used routed propagation delays at all three corners. Static timing checked setup and hold separately.

- [Verified result](identified-output-repair.json)
- [Pin traces, timing reports and check results](build4-output-repair-evidence.zip)
- [Reproduce the 100 ns check](checks/README.md#reviewing-the-routed-bounds)

### First layout

The first build-4 layout used the same 40 MHz clock, floorplan and 10 ns external allowance in each direction as the earlier prototype. The only RTL change from that prototype was the loader identity. Engine 0 used its default UIO0 clock and UIO1 data pins. The deadline fixture loaded a 23-word alternating-data program so that every pulse produced a measurable transition. The separate channel-selection experiment above used the 76-word program.

The build passed all 28 physical checks, 10 applicable Tiny Tapeout prechecks and six functional gate regressions. Both engines reported build 4 and the edge-shift feature through the routed loader pins. The least setup slack was +1.504 ns and the least hold slack was +0.144 ns. Those numbers describe the internal 40 MHz clock constraint. The reader has a separate 100 ns deadline. [Routed results and artifact hashes](identified-route-observations.json)

| Cell corner | Latest transition on the original phase grid | Late samples | Calculated all-phase upper bound |
| --- | ---: | ---: | ---: |
| Fast | 95.850 ns | 0 / 625 | 97.534 ns |
| Typical | 96.762 ns | 0 / 625 | 98.616 ns |
| Slow | 98.392 ns | 0 / 625 | 100.514 ns |

We repeated the slow-corner replay with the reader clock offset by another 0.25, 0.50 and 0.75 ns. The latest transition across all four slow-corner grids was 98.892 ns. Across all three corners, the reader saw the expected bit at 100 ns and again late in the low phase on all 3,750 tested edges.

The primary sweep and the extra phase offsets use the same routed netlist and slow-corner delay file. Each trace records the reader's actual clock-rise timestamp as well as both sampled bits. [Quarter-nanosecond sweep and trace hashes](identified-quarter-phase.json)

The [timing evidence ZIP](build4-timing-evidence.zip) contains the six pin traces, the three endpoint reports and the slow-corner rising-clock check. After unpacking it, run `shasum -a 256 -c SHA256SUMS` in the extracted directory. The [primary](identified-route-observations.json) and [quarter-phase](identified-quarter-phase.json) receipts give independent hashes for the traces.

The conservative slow-corner calculation exceeded the deadline by 0.514 ns. Restricting the input path to the rising clock edge specified by the HX711 still gave 100.308 ns. Relative to the earlier prototype, the input path accounted for about 0.894 ns of lost margin and the output path for 0.336 ns.

## Scope

The original 8×4 comparison used the 40 MHz source at commit `01722a8e1a463ff4157c3dcb5552b41dd14d93f6`. Both build-4 layouts used the same RTL hashes. The Linux guest ran against RTL. The faster reader used each layout's routed digital model and nominal extracted interconnect. Board and ADC behavior remain unmeasured.
