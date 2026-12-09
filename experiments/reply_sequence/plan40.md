# Pre-execution 40 MHz extension plan

Written 2026-10-30 after the 20 MHz baseline passed. Preserve every existing
snapshot and capture. No production RTL changes or hardware queue. Run unchanged
9c9ca33 RTL at 25 ns per core clock and keep the same physical bus timing by
scaling core-clock counts: SPI phases/setup/hold/gaps 64→128; UART bit period
128→256; watchdog units 64→128; temporary stalls and long-idle budgets double.
The physical SPI half-period remains 3.2 µs, UART period 6.4 µs, and watchdog
budget 819.2 µs. Release tolerance remains 16 core clocks, hence tightens to
400 ns; sample setup/hold observation scales to one core clock, 25 ns.

Expected outcome: the same 84/86-word application and 92/94-word arbitrary-frame
images work with only LIMIT immediates adjusted; no sequence/state instructions
change. Both engines, phases 1/13/24 ns, all abort positions, extra clocks,
watchdog/restart and peer UART checks should pass. Retain failures. Bind profile
metadata, actual fixture clock parameter, source hashes, program/image hashes,
and watchdog/UART instruction counts. Independently validate observer profiles.

Assess reuse of the existing Linux MAX bridge, but do not extend this bounded
RTL proof into a new guest/IPC integration project. Any Linux result requires
real Linux application capture and cannot be inferred from this pin fixture.
