# Recovering checksum replies over SPI

This experiment combines the candidate's byte operations with the existing
SPI recovery technique, using firmware only. It leaves the candidate RTL,
production RTL, frozen release and historical experiments unchanged.

A mode-0 controller sends a configured number of MSB-first payload bytes, then
clocks out one computed reply byte. The firmware supports an eight-bit sum,
CRC-8/SMBus and reflected CRC-8/MAXIM. Payloads arrive on the pins, rather than
being compiled into the program. These operations compute a checksum reply;
they do not validate a separate checksum field supplied by the controller.

The intended improvement is recovery within the same program. If chip select
rises during a request or reply, the target releases MISO and waits for the
next selection. A new selection resets the accumulator so a partial frame
cannot contaminate its reply. Starting with chip select already low waits for
deselection before accepting a transaction. A selected transaction with a
stopped clock expires through the existing watchdog and needs an explicit
restart of that engine. The other engine continues transmitting UART.

## Contract and scope

Logical pins are MOSI 0, MISO 1, SCLK 2 and active-low CS 3. Only MISO is an
output. Two physical mappings exercise both engines. The fixed transaction
length is selected when assembling the program; this is not a variable-length
SPI device or a sensor register model.

The prospective wire contract is the same at 20 and 40 MHz: SCLK high/low,
CS setup and CS high intervals are at least 1.6 us, MISO setup/hold is at least
50 ns, and deselection releases MISO within 800 ns. UART stays at 156,250 baud.
Those are digital fixture requirements, not measured pad or board limits.

The main four-byte matrix uses an explicit 819.2 us watchdog to bound stalled
transactions. The default firmware budget is 13.1072 ms at either clock, and
the maximum-length boundary tests use that larger budget. The watchdog is
armed once per selection and is not refreshed by active-frame polling.
Expiry takes priority over ordinary recovery, so deselection near expiry may
still require host restart. The plan records which outcome each case requires.

The experiment checks every request/reply bit interruption in the four-byte
matrix, retries with changed payloads, computation boundaries, extra clocks,
startup selection and selected-clock stalls. Additional cases cover literal
checksum vectors and payload-length boundaries. Each busy UART output/enable
trace is compared with an isolated reference covering the complete interval.
Actual project-clock edge observations establish the selected 25 or 50 ns
cadence across the capture.

## Running locally

Use installed Icarus Verilog tools and a fresh output directory:

```sh
python3 -B experiments/checksum_recovery/run.py \
  --iverilog /absolute/path/to/iverilog --vvp /absolute/path/to/vvp \
  --output build/checksum-recovery-fresh
```

The runner captures source and tool identities, executes the copied source in
a fresh process, and retains raw pin/clock traces, stimuli, program images and
audits. An existing output directory must not be reused. The independent
observer checks event placement, exact scenario inventories, reply values,
output ownership, release timing and UART behavior. Deliberately broken
programs and damaged observations test whether those checks can reject errors.

This is a local RTL experiment, not a hosted workflow or Linux-driver test.
It adds no SDF delays, power analysis, board operation or silicon measurements.
Any failures and subsequent repairs remain separate observations; a simulator
exit alone is not a passing result.
