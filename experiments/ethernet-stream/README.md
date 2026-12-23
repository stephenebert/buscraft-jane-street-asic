# Can I check the second frame before the third starts?

My [first receiver](../ethernet-burst/) saved a frame and then checked its CRC. I sent two good frames 9.6 µs apart, measured from the end of the first to the start of the second. I got one bad CRC. The checker had read alternating bytes from different frames.

I stopped saving the payload. With these [four programs](firmware.py) I got two good CRCs on exactly the same input. I used the same 50 MHz chip, the same loader and the same digital Manchester testbench. I changed the programs and their pin assignments.

## What I saw on the pins

Each frame has seven preamble bytes, a delimiter and 64 MAC bytes including the FCS. At 10 Mbit/s that's 57.6 µs on the wire. The minimum gap gives me 67.2 µs between starts.

| Input | Decisions on both RTL and functional gates |
|---|---|
| All eight [original schedules](../ethernet-burst/verify.py), including recovery probes | 122 good frames accepted. That includes both close pairs and the 32-frame burst. |
| 64 frames at minimum gaps | 32 accepted, 32 damaged frames rejected |
| 256 frames at minimum gaps | 135 accepted, 121 damaged frames rejected |
| 16 starts spaced 67.205 µs apart | Eight accepted, eight damaged frames rejected. The extra 5 ns per gap moves the first edge through all four SRAM turns. |
| The same good frame three times, 80 µs between starts | Accepted at nominal rate, **falsely rejected** at −100 ppm, accepted again at nominal rate |

In the 256-frame run, DONE rose 6.407 to 6.967 µs after the end of each frame. Every pulse cleared by 7.227 µs, inside the 9.6 µs gap.

I tried the slower sender after seeing how much the program depended on its starting phase. At that launch phase the first edge was 2 ns before a sampling clock. By the end of the slower frame the sender had slipped nearly 6 ns. The pins gave me `3B6BA74C` in place of `DEBB20E3`. The checker counts clocks from the first edge. It never adjusts to the sender again within a frame.

The two longer bursts have changing source and destination addresses and payloads. I generated the FCS first, then flipped a bit in selected preambles, delimiters, headers, payloads or FCS fields. I left the first preamble bit intact. One reset and upload per schedule, with no host intervention during capture.

This is a fixed-length CRC and synchronization check. I can't recover the payload from the result. I didn't check for illegal Manchester symbols, test a physical link or apply propagation delays. The [earlier jitter tests](../../docs/receive-retry.md#receiving-ethernet) used a different sampler.

## Five clocks per bit

An Ethernet CRC fits in four bytes. I gave each engine one byte. Let `S0` be the low byte of the running reflected state, initialized with all four bytes set to FF. For an incoming byte `b` I need the following update. Each line uses the old state.

~~~text
F  = b XOR S0
S0 = T0(F) XOR S1
S1 = T1(F) XOR S2
S2 = T2(F) XOR S3
S3 = T3(F)
~~~

To get the four T values, start with F in a 32-bit word, shift right eight times and XOR in `EDB88320` after each shift that lost a one. Read the result low byte first.

Buscraft has an eight-bit CRC step with a programmable XOR mask. I used Z3 to find sequences of masks that produce each byte of that result. I asked for the right answer on each of the eight single-bit inputs. Shifts and conditional feedback are linear over bits. The four sequences take 10, 8, 8 and 8 clocks. The assembler checks **all 256** inputs directly. You don't need a solver to build or test them.

The awkward part was fitting the XOR with S1 between samples. I used the two halves of the Manchester bit. Engine 1 sends one bit of S1 over UIO1. If it's set, engine 0 samples the first half of UIO0. Otherwise it samples the second. Both paths take five clocks.

That gives me the next input byte XOR the previous S1. One more XOR with the T0 I just computed gives me the next F. Engine 0 writes it to word 0. The others read it on their own turns. UIO2 and UIO3 carry S2 and S3 down the chain. A dummy store and a pair of pin tests during the preamble tell me which instruction schedule fits the grant phase. The loop takes 40 clocks, so the same schedule works for every byte.

I shift the final 32-bit remainder out on UIO4, low bit first. Sample it on rising edges of UIO5. UIO7 pulses once per decision. UIO6 is high with it only for a correct preamble, delimiter and CRC residue. The [checker](verify_stream.py) rebuilds the input edges, checks every output bit against independent long division and compares the verdict to the packet. It checks the slow sender's false rejection separately. The [pin traces](captures.zip) matched byte for byte across the two models. I saved one copy and [both sets of hashes](results.json).

## Check or rerun

From the repository root with Python 3.11 or later, check the saved recordings including the slow sender.

~~~sh
python3 -B experiments/ethernet-stream/verify_stream.py --long
~~~

To rerun the changing pair, use Icarus Verilog, a checkout with commit `0412b55` available and the [physical archive](../../docs/current-release.md). Use a new output directory.

~~~sh
python3 -B experiments/ethernet-stream/replay_stream.py \
  --physical /path/to/Buscraft-physical.zip --out build/stream-pair --case pair --gates
~~~

Replace `--case pair` with `--long` for all 12 schedules. Omit `--gates` for RTL alone. The [runner](replay_stream.py) uses the archived rig and its original assembler in scratch. It verifies all four program images before simulation, then compares the new recordings with the saved results. I used Icarus 14.0 development revision `5591c2dde`.
