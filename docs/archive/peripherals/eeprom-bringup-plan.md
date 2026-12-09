# EEPROM bring-up preparation gate

September 27, 2026; recorded before this stage's tests. Finish collection,
measurement tooling and the source-derived harness before making a purchase
proposal. Preserve the existing ASIC, FPGA, 58-word image, Pico preparation
files and all prior results. No board access or purchases occur in this gate.

The new recorder samples eight input-only channels at nominal 10 Msps for
16 ms: SDA, SCL, trigger, 1 MHz FPGA probe, controller DONE, host request,
host ACK and reset_n. Finite PIO/DMA capture, CRC and loss checks must fail
closed. Trigger WAIT precedes sample zero; the rising trigger edge itself has
no recorded prehistory. Bound its modeled phase uncertainty explicitly rather
than inventing a timestamp. A separate host calibration image measures the
probe with the host Pico's own 20 Msps timebase and holds command/request zero.
It reasserts FPGA reset after its finite acquisition. GP28 is permanently an
input probe tap, never a drive or service marker.

The portable model/host and original two-channel host capture remain unchanged.
A new main wrapper adds an explicit event-count/end marker and an isolated
14 ms CPU-service suspension control at the first divergent proposal. Each
case has a separately declared firmware identity and expected outcome. The
new build includes ordinary/fixed/stale/stopped host images, two controllers,
old recorder, new recorder and host probe. Keep dependent notices beside all
firmware artifacts; cross-compilation alone is not hardware validation.

The collector must take explicit, distinct serial paths, fully open them and send
one nonarming `?` identity query to each before waiting for banners. Firmware
must not emit its banner before that query: pyserial 3.5 asserts DTR before
purging the input buffer during open, so a banner triggered only by connection
can be lost. Queries do not arm or run a case and are never retried. Then arm recorder/controller
before host, preserve raw bytes in a fresh directory and use bounded waits.
It must never automatically retry or scan/open devices. Simulated streams must
exercise fragmented binary transfer, wrong roles/configurations, missing end
markers, disconnects, truncation, bad CRC, extra data and arm-order failure.
Collection and schema success are separate from physical case acceptance.

A separate evaluator joins independently decoded wires with host/controller
records and the host probe result. It must check the expected actual bytes and
ACKs, observed programming STOP and first conflicting reply, retry separation,
DONE/reset ordering, probe period ratios and bounded request/ACK and launch
service. Its synthetic acceptance fixtures are wiring/timing models only;
mutations of byte, ACK, clock, completion, freshness and missing records must
be rejected. A synthetic tag cannot produce a physical-success claim. Declared
clock tolerances and latency guards must be documented before measurement.

The harness matrix must agree with the pinned FPGA map, Pico physical pinout,
firmware channels and drive directions. No 5 V or reserved GPIO endpoint may
enter a signal net; regulator outputs must not be joined. Show both ULX3S
connector numbering conventions and require actual mating-view/voltage checks.
Primary seller data can establish availability, but undocumented board revision
or fitted headers remains unresolved until verified, not assumed compatible.

Completion of this gate means tested preparation software, flashable binaries,
notices, a source-derived wiring guide and an explicit physical acceptance
procedure. It does not mean actual device interoperability, a fully reproduced
historical Zephyr driver, analog timing certification or guaranteed selection.

## Declared numerical checks

Use the 1 MHz diagnostic probe as a relative time reference; no trace establishes
an externally calibrated SI second. Each recorder run needs at least 200 full
probe periods before reset, mean 10 samples/period within 0.1%, and individual
periods 9–11 samples. The host calibration needs at least 1,000 full periods,
mean 20 samples/period within 0.1%, and periods 19–21 samples. Compare host and
recorder timelines using their measured ratios, allowing 5 us plus 0.1% of
elapsed time for phase, ratio estimation and inter-run drift. This allowance
is a predeclared acceptance assumption to validate physically, not a proven
oscillator or metastability bound.

Require request/ACK matching within 100 probe periods plus 1 period of sampling
allowance. For each launched reply, its first observed ACK/data clock must fall
within the 200 us guard even after timeline uncertainty. Require the disputed
ACK/NACK before the independently observed STOP+2,000-probe-period boundary;
the delayed retry must start at least 4,999 probe periods after the NACK STOP
(the 1-period allowance covers sampling). Ordinary DONE and reset occur within
10,000 probe periods. The stopped-host control instead requires DONE first,
SCL held low until release at 12,800–13,150 probe periods from capture onset,
and reset only after that release. Reset must release the stale-choice hold.
These windows are fixture acceptance rules; failure preserves the trace and
requires diagnosis rather than changing the verdict to pass.
