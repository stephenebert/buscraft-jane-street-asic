# Which earlier workloads ran again at 50 MHz?

The submitted chip is the four-engine 8×4. I reran earlier workloads on its RTL and routed logic using a 20 ns clock. The two models agreed on all 286 JTAG, SPI, reply and pulse cases. I also compared the application results with the preceding four-engine replay of those workloads. Of the 286, 278 reproduced the earlier outcome and eight improved. [50 MHz run record](../results/build7/history.json)

| Where the workload came from | What the 50 MHz rerun showed |
| --- | --- |
| 6×4 and early firmware | 77 JTAG, 64 SPI recovery, 89 computed-reply, 28 checksum and 28 prearmed-pulse cases made up the 286 pairs. The eight changes were SPI recovery cases at 200 and 300 ns half-periods, each at four starting phases. |
| 6×4 Linux experiments | For stalled I²C I booted five guest images from the 20 MHz tests and five from the later 40 MHz tests. Each busy boot completed 781 UART frames while the other engine waited for the host. The separate MAX31855 [delay sweep](archive/notes/revalidation-20261027.md) used 42 settings on each model. The wire traces matched in all 42 pairs even though the old display prediction disagreed with 78 software readings. |
| Earlier interrupt and trigger tests | The 39 MCP23017 and 53 GPIO boots include 11 blocked expander reads and two missed active-low events. In the separate trigger replay, all 1,920 decisions carried over, including 180 controls or misses. Of those histories, 960 retained the earlier timestamps. |
| Two-engine 8×4 at 40 MHz | The five [MAX31855 acquisition boots](final-8x4-acquisition.md) tested extra diagnostic reads, a missing rearm and a frozen frame. PS/2 and Wiegand were added in firmware after this hardware froze. At 50 MHz the two models agreed on all 56 transmit traces. PS/2 passed 32 of 34, with two unsupported mid-frame inhibits. Wiegand passed all 22. |

## Modbus at 50 MHz

I retimed the two-engine register reader for 19,200 baud and reran the nine-request test. Five reads got replies and four invalid requests kept TX idle on both RTL and functional gates. In the [historical replay download](#check-the-recordings), the two records are `receipts/history/modbus/fc03-rtl/verified.json` and `receipts/history/modbus/fc03-gates/verified.json`. The [original diagnostic](modbus-diagnostic.md) gives the 40 MHz results.

**Gap before the first CRC byte.** At 50 MHz one clock is 20 ns. A 200-clock gap (4.00 µs) still got a reply. At 237 clocks (4.74 µs) the checksum engine accepted the request, but the reply pin stayed idle. The next ordinary request got a reply. Both RTL and gates reproduced those cases. RTL also showed silence and then recovery at 238 clocks (4.76 µs). Open `modbus/rtl-grid/result.json` and `modbus/gates-boundaries/result.json` in the [quick-review download](current-release.md#get-the-review-package). Each folder also contains `pins.csv`. The cases are named `gap-200`, `gap-237` and, on RTL, `gap-238`.

**Late reply.** In a separate functional gate run, the bridge held back a valid reply until after the client's 100 s wall-clock timeout. Seven late bytes were waiting. The client called `modbus_flush`, the queue dropped to zero, and its next read returned `96E1` on the same open descriptor. The [historical replay download](#check-the-recordings) includes `receipts/history/modbus/late/verified.json`. It records the pin hash, both queue depths and all three client results.

## What changed with the clock?

I kept the elapsed bus intervals where the 20 ns clock allowed them. For the stalled-I²C test, a UART bit took 128 clocks at 20 MHz and 320 clocks at 50 MHz. Both give 6.4 µs. The watchdog setting changed from 1,250 to 3,125 to keep the 16 ms deadline. For JTAG, the old 650 ns TMS clock period needed 32½ new clocks. I rounded it to 33 clocks, or 660 ns. The 700 ns data clock took exactly 35 clocks. The old and new gate traces for engine 0, pattern 0 contain 14 intervals at 650 and 660 ns respectively, and 42 at 700 ns in each trace.

## Check the recordings

Sign in to GitHub with an account that can read this repository, then [download Buscraft-historical-replays.zip](https://github.com/stephenebert/buscraft-jane-street-asic/blob/d04faaca9110e6b4ea11482bca5add57bed862f0/results/build7/Buscraft-historical-replays.zip?raw=true). The link serves the same 30.8 MB ZIP as the draft release. From your downloads directory, check its SHA-256 and run the replay with Python 3.11 or newer.

```sh
echo '6b1a4d3f989e018163d4fc11dbcc79768342cfe709105a42a2e966ef414c73ec  Buscraft-historical-replays.zip' | shasum -a 256 -c -
unzip -q Buscraft-historical-replays.zip
cd Buscraft-historical-replays
python3 -B verify.py
```

Look for a final `PASS` after 1,004 file checks. If you have checked out the review tag `buscraft-review-50mhz-r2`, run `python3 -B verify.py --checkout /path/to/buscraft-jane-street-asic` to compare the three top-level records with that checkout. Both commands work offline. To inspect a capture yourself, find its SHA-256 in the index and open the file of that name in `data/`. Identical captures share one file.

| Evidence in the download | What you can check offline |
| --- | --- |
| All 286 serial and pulse cases | Open `index/matrix.json` for the 894 file comparisons. The two files in `examples/` named `jtag-original.csv` and `jtag-50mhz.csv` show the clock periods above. |
| All 56 PS/2 and Wiegand transmit cases | Compare and decode the pin captures from both models, including the two unsupported PS/2 cases. |
| Selected Linux captures and the run receipts | `index/linux-captures.json` identifies 33 files from the five MAX31855 acquisition cases, the four held-line traces, and one GPIO and one MCP23017 example. For the rest of the Linux boots and trigger histories, the download gives the archived results and hashes. Repeating the original guest boots requires the separate simulation environment. |

The [historical group record](../results/build7/history.json) and the [Linux boot record](../results/build7/linux.json) identify the 50 MHz netlist and the underlying run receipts. The Linux suite counted 200 boots, including 158 against the functional gates and 42 against the RTL. Its digital link delays model the connections in the test fixture. QEMU could pause while a transfer completed. All timings here come from simulation.
