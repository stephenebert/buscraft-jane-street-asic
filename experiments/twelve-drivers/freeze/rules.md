# Prospective Linux I²C challenge · private protocol v1

Can previously untried register maps be brought up with one Buscraft sensor template and one fixed on-chip alarm program under unmodified Linux drivers? This supervised test measures portability and fault detection within a specific panel. It cannot estimate Linux-wide coverage or bug prevalence.

## Sampling before writing device profiles

* Use the explicit 24-file convenience pool in pool.txt. Each is a different Linux 7.3.8 drivers/hwmon/<name>.c I²C driver with a candidate temp1_input path, a named I²C ID and temperature data expected through one-byte register pointers with 1–2 byte replies. This favors register-based sensors. Fixed fractional/status registers can supplement the changing register. Pin the client ID to the stem, including jc42 for a named JEDEC-compatible chip. No alternative IDs if one fails. No qualification by live trials. The preceding 27-driver archive exclusions are in excluded.txt. No replacement for unsuitable register maps, nonbinding clients, caches or missing documentation.
* Linux 7.3.8 archive SHA-256 92e118f37ec9971bb20f91144cc5907fac4af7899f60109681ce2462e0e22eec. Project e5cf514bd71b556d6cf6f37d16bd97148d0a147b. Offline ARM64 QEMU, pinned matrix image and virtual I²C adapter. Explicit enumeration by sysfs, stock driver code, temp1_input read seven times about 8.1 guest seconds apart. NACK plumbing maps to errno 121. Fixture and guest instrumentation allowed.
* Freeze this directory before fetching the future drand quicknet round in round.txt. Round = 1 + floor((UTC Unix seconds at reservation - 1692803367)/3) + 30. Retrieve its raw response using an anonymous public GET, cross-check a second mirror where available. No redrawing. Sort ascending by SHA-256(SHA-256(raw 48-byte signature) || ASCII stem) then stem, take first twelve per draw.py. This is a local commitment without a public timestamp.
* One fresh isolated author context per selected file. Provide only the public part, interface, driver source location, datasheet task and common rules, no other profiles or runs. Query public datasheets by chip name only. Author a minimal device profile with address, pointer, width, A and B on-wire bytes, expected Linux values in millidegrees, fixed auxiliary replies and justification. Up to ten auxiliary registers. Linux source is open book. Hash the first complete hand-in before testing that profile. No author access to test outputs, no post-result fixes to entries. Missing or invalid submissions count against the denominator. Shared firmware and harness may be developed after the draw using synthetic transfers only. Lock common programs before first Linux run. Allow infrastructure retries for interrupted processes, I/O or setup failures with unchanged scored inputs, record them. Preserve initial results. Corrections after a scored failure are diagnostic only.

## What the chip model must do

One identical checker instruction sequence across the panel. Only immediates for 7-bit address, pointer, width and expected A/B bytes may vary between devices. Checker cannot use target memory, host verdicts, Linux status or an indication of which arm is running. The only inputs are SDA, SCL and a pulse on UIO2 at the first bus transfer of each sysfs sample. No pulse for probe. If a sample never triggers a register read it fails coverage. Engine 0 emulates a minimal subset of registers, engine 1 drives a sticky binary alarm on UIO5, reset at each pulse. No host-injected data or acknowledgements. 50 MHz, 1320 ns bus half-period, 3 ns initial offset. Simulate active RTL and routed functional gates, with loader write and readback. No timing annotation or physical hardware claims.

Each driver gets four cold boots, crossing both models with both arms. Score the entire driver once. The expected nominal sequence is A B B A A B B. A and B must yield distinct declared sysfs numbers. Both arms are identical through probe. Control is clean throughout. In the challenge, change only reads of the selected pointer as follows.

1. A, clean.
2. Instead of B repeat the last value A (stale).
3. B, clean.
4. Instead of A transmit A with bit 5 of the first wire byte flipped (XOR 0x20).
5. A, clean.
6. Instead of B withhold the read-address ACK after the pointer.
7. B, clean.

The target applies the intervention to every matching read in that sample, including retries. The checker knows the nominal sequence, never the challenge schedule. A repeated value alone is not an error. The data-bit flip is a wire-level change and may affect a flag rather than the numerical result.

## Primary endpoint

Pass a row only if **all four** boots bind the intended Linux driver and complete, every sample reaches the intended read, raw data or missing ACK matches the schedule, the alarm is clear on probe and every clean sample and asserted for each injected fault, and all clean sysfs samples including recoveries equal the author's predictions. Check wire events independently from pin logs, reject contention and record Linux outcomes. Require equivalent observed transactions, alarm decisions and Linux sample outcomes for RTL and functional gates in each arm. Guest timestamps are immaterial. Linux need not detect the fault. Record fault-phase sysfs values and errno separately, without calling unexpected results kernel bugs absent further evidence.

10–12 passes meet the target. 8–9 are inconclusive. 0–7 miss. All twelve appear in the report, including failures. No rerolls or changed thresholds. Every clean sample includes both no-fault controls and the four clean reads of each challenge. No paper, GitHub, hardware or publication changes.
