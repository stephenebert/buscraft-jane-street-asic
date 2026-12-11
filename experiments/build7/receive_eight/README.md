# Can one engine receive a new request and answer it?

**Seven of eight roles met the registered criteria.** All eight passed on RTL. Four native responders and three diagnostic receivers also passed on the routed gates within 30 minutes. DALI reached the gate simulator’s wall-time cutoff. In a separate 54-minute run on the same netlist, all 270 DALI pin records matched RTL. [Extended run](supplement/dali/supplement.json)

Each engine received two valid inputs, a specified faulty or irrelevant input, and a final valid input without a restart.

For example, the Microwire peer stopped a write after four bits and asked for the stored byte. The chip returned 6A, the last complete write. The next complete write changed it to FF. The independent decoder checked the dummy bit, all eight data bits, active drive and release at deselection. [Pin evidence](evidence/microwire/result.json)

| Drawn role | Kind | Words | RTL | Routed gates, 30 min cutoff | What the captured pins showed |
| --- | --- | ---: | --- | --- | --- |
| [1-Wire (DS18B20)](evidence/onewire_link/result.json) | Native reply | 348 | Pass | Pass | Read all nine scratchpad bytes, including CRC. Aborting a write before its first data bit preserved the previous TH byte. |
| [DCF77](evidence/dcf77/result.json) | Diagnostic report | 254 | Pass | Pass | Reported minutes 19, 30 and 44. Inverting minute parity suppressed the intervening report. The minute clock was accelerated 100,000×. |
| [SWD](evidence/swd/result.json) | Native reply | 245 | Pass | Pass | Wrote a MEM-AP address and retrieved it through a posted read and DP RDBUFF. A header parity error yielded no OK acknowledgement and preserved the last address. |
| [DALI](evidence/dali/result.json) | Native reply | 194 | Pass | Timeout | RTL and the extended gate run returned DTR0 bytes 14, 68 and E6 (hex) at 1,200 bit/s. An unaddressed query was silent. The next load and addressed query succeeded. |
| [Infrared RC-6](evidence/ir_rc6/result.json) | Diagnostic report | 189 | Pass | Pass | Reported D6, 5D and F9 (hex). A leader with no command produced no report. Wire timing was accelerated 20×. |
| [Microwire (93xx46A)](evidence/microwire/result.json) | Native reply | 69 | Pass | Pass | Read back E9, 6A, 6A and FF (hex). Deselecting after four write bits preserved 6A. The final complete write changed it to FF. |
| [ATA5577C (T55xx)](evidence/t55xx/result.json) | Native reply | 179 | Pass | Pass | Returned four 32-bit Manchester words on the digital tag output. A truncated block read fell back to regular block 1. A fresh access then returned the selected block. |
| [AM230x](evidence/am230x/result.json) | Diagnostic report | 375 | Pass | Pass | Reported humidity low bytes AB, F3 and D5 (hex). A host start with no sensor response produced no report. The peer supplied both sides of the input exchange at 4× wire speed. |

## What was fixed before testing

The private [registration](PLAN.md) accounted for all 49 entries in the earlier external decoder screen. Three needed more pads than one engine could observe, and eight had prior comparable receive results. The [ledger](ledger.tsv) records every decision. The [first signed beacon](role-draw.json) selected eight of the remaining 38 without replacement. The selection threshold for a headline was six complete roles.

Eight fresh internal AI sessions each saw their own public assignment and practice inputs. The peer and grading implementation for each role was committed before dispatch. The [firmware lock](firmware-lock.json) preceded the [second signed beacon](input-draw.json) by 92 seconds. No image changed for grading. A [source audit](controls/source-audit/README.md) rebuilt every image and checked that replies came from pin inputs and stored state. The signed beacon proves which values were drawn. Private GitHub timestamps do not provide public contemporaneous witnessing.

The hidden draw changed values and the initial idle phase. The operation order, fault position and fixture rates were public. The small test domains allow overlap with practice: four of 24 valid projected fields also appeared among that role’s three valid practice fields. Each role has one specified fault. A receive/report role proves the chip decoded the incoming field. A native reply additionally used the return signaling on that bus.

The chip ran at 50 MHz on frozen RTL and the hosted routed netlist in four-state functional simulation, with no SDF. Each complete pass required identical full external pin histories across the models. The checker separately rejected a changed expected field and missing DUT replies. The diagnostic roles additionally used the unmodified sigrok decoder on the peer input. The five native roles used independent pin parsers. The [public controls](controls/report-audit/README.md) exercise the diagnostic input decoders.

[Replay instructions](REPLAY.md) and [frozen hardware hashes](../blind/freeze.json).

The registered DALI attempt stopped at 30 minutes of simulator wall time. Its 127 recorded pin samples are an exact prefix of the RTL capture through 107.503 ms of wire time. The full session needs 13,687,538 clocks. The registered score includes the timeout.

## Extended DALI run

The separate, longer native four-state gate run completed in 54.1 minutes. The pin checker decoded the three expected backward replies and found no reply to the wrong address. The netlist, firmware, peer, loader and cell models matched those used in the registered run. Both altered-response controls were rejected. [Extended DALI capture and receipt](supplement/dali/supplement.json)
