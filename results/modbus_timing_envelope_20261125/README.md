# Modbus RTU sender timing

This follow-up to the [two-engine register reader](../../docs/modbus-diagnostic.md#two-engine-follow-up) held the firmware, pin routes and 40 MHz chip clock fixed. The sender swept one timing variable at a time for a valid, single-register read of `0x0120` at unit `0x11` with function 03 and 8N2 framing. The nominal 19,200-baud fixture used 2,083 clocks per bit and checked both `0x0120` and `0x0121` before the sweep. [Predeclared plan](acceptance.md)

## Tested brackets

| Sender change | Last passing test | First silent test |
| --- | ---: | ---: |
| Faster contiguous input | 2,067 clocks/bit | 2,066 clocks/bit |
| Slower contiguous input | 2,085 clocks/bit | 2,086 clocks/bit |
| One idle gap before the first CRC byte at the nominal rate | 4.00 µs (160 clocks) | 4.75 µs (190 clocks) |

The 28 changed points on RTL produced 11 expected replies and 17 silent outcomes. In every silent case the captured request decoded with a valid CRC and the checksum engine asserted its verdict. The next nominal request succeeded after each of the 17 silent cases while both engines stayed armed. The silent cases include a deliberately broken frame with a two-character gap.

The replay of the six bracket points, two nominal controls and three recovery windows produced identical captures on RTL and the final routed netlist, with 3,909 pin rows per model. The two gap points add about 0.077 and 0.091 bit times, respectively. The replay exercised each bracket point once per model. These are discrete results for one request and gap position in a digital model. The routed replay used functional gates with delay annotation disabled. [Verified timing receipt](verified-result.json)

## Inspect the captures

The [capture archive](modbus-timing-evidence.zip) contains the primary RTL sweep, both boundary replays, the selected replay plan and the original decoded observations. Each session's `session-events.txt` retains the arm, window and final state lines from the simulator log. The verified receipt records the pin-file hashes and the final netlist hash associated with Tiny Tapeout run `45102735164`.

Download the archive and its [checksum](modbus-timing-evidence.zip.sha256) to the same folder. These commands check the archive, compare the boundary pin captures byte for byte and print the digests recorded in the timing receipt.

```sh
shasum -a 256 -c modbus-timing-evidence.zip.sha256
unzip -q modbus-timing-evidence.zip
cd modbus-timing-evidence
cmp rtl-boundaries/pins.csv gates-boundaries/pins.csv
shasum -a 256 rtl-grid/pins.csv rtl-boundaries/pins.csv gates-boundaries/pins.csv
```

## Guarded late reply

A separate Linux fixture used upstream libmodbus 3.2.0 through a pseudo-terminal connected to the modeled pins. The bridge held a valid reply until the client reported a timeout, then delivered it while the client was idle. The application measured seven queued bytes before calling `modbus_flush` and zero afterward. A read of the other register returned `0x96E1` on the same open descriptor. The RTL and functional gate captures matched across 1,090 pin rows. This result covers recovery with the application's explicit flush and the bridge's idle-only delivery. [Verified guarded-run receipt](guarded-late-reply.json)
