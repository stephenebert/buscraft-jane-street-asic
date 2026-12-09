# SPI recovery while the peer runs UART

Acceptance plan recorded on 2026-10-10, before experiment execution. The
engineering baseline is flex-v3 commit
`39baefd6d366a2acd9d109141b951e8599530738`; the starting documentation checkout
is `a49f9e15ff23c3864f25ebb0046508f3b4f4cf70`. Preserve that release, its ZIP,
qualification records, and the original `spi_target_program()` unchanged.
The repository remains private. This is a firmware experiment on the existing
chip, not a new hardware design or verification-method originality claim.

## Practical question

Can a downloaded SPI target abandon a partially received command or reply when
chip select rises, release MISO without further SCLK edges, and correctly serve
the next transaction without a host STOP, START, reload, resume, or reset while
the other engine continues to transmit UART with unchanged timing?

The protocol remains deliberately small: mode 0, MSB first, one command byte
followed by its echo during eight further clocks, with CS low across both bytes.
This does not add another SPI mode, a transaction FIFO, arbitrary-length
messages, a streaming host interface, or an asynchronous chip-select gate.

## Frozen acceptance contract

- Use only existing flex-v3 instructions and no more than 128 words. Production
  RTL, the host interface, routing hardware, timing constraints, and the
  original SPI firmware generator must remain unchanged.
- For the accepted demonstration, SCLK high and low phases are each at least
  **32 core clocks**. CS is high for at least 32 clocks between frames and is
  low for at least 32 clocks before the first rising SCLK edge. Start from a
  known deselected bus. These are explicit framing requirements, not a promise
  to capture a brief CS pulse or recover with arbitrarily fast reselection.
- MISO must become undriven within **16 core clocks** of external CS rising,
  including the digital input synchronizer and firmware polling latency. At
  the 20 MHz design target this bound is 0.8 microseconds. Record actual latency
  from the external event and output-enable transition; do not substitute an
  internal branch timestamp or call the release instantaneous.
- After that release and throughout the required deselected interval, MISO
  must remain undriven. Only MISO may be driven by the SPI engine. Abort must
  not leave a delayed direction-enable instruction that re-enables MISO while
  CS remains high.
- The next correctly framed transaction must return all eight echo bits of
  the new command. This public-pin echo is the observation of correct command
  capture; there is no separate RX-register readback claim in this fixture.
  Previous partial receive contents cannot be mistaken for the next command.
  Require driven data, not a matching value supplied only by a pull-up or
  default input.
- Require at least one core period of stable, driven MISO before and after
  each reply sampling edge. Report setup and hold at the pins independently of
  the response-byte check. The accepted rate is this conservative digital
  fixture contract, not an electrical SPI compliance result.
- UART must be active across the SPI interruption and the subsequent valid
  transfer. Its output value and output-enable trace must equal an isolated
  reference at the same core-clock offsets, and an independent pin decoder
  must recover the expected repeated payload with valid 8-N-1 framing.
- Deselecting and waiting beyond the selected frame-watchdog budget must not
  fault the rearmed target. Separately, a selected frame stalled beyond its
  watchdog budget must fault and release outputs. Recovery from that deliberate
  watchdog fault is outside automatic CS-abort recovery and may require host
  intervention; report it separately. Automatic recovery requires at least 16
  clocks of watchdog budget remaining at deselection: expiry has priority over
  firmware execution, so a CS edge just before expiry need not recover.

## Matrix and observations

Use the public flex-v3 loader and physical UIO pins. Exercise both assignments
of SPI and UART to engine 0/1, with two nondefault pin maps recorded in the
fixture manifest. Establish valid exclusive output reservations before
starting either engine, and read back the descriptors. The peer must not be
stopped or reset to recover the SPI engine.

The ordinary full-frame matrix includes every command byte, 0 through 255.
Exercise external event offsets 1, 13, 27, and 49 ns after a falling core-clock
edge with a 50 ns clock period. These cover different sampled timing phases;
they do not model metastability or analog pad delay.

Abort before and after every rising edge of the 16-edge command/reply frame,
including the boundary after the eighth command edge and the final reply edge.
Include a selected frame with no first SCLK edge and selected pulses of 1
through 12 core clocks without SCLK. Those short pulses are not valid command
frames: they must be ignored or abandoned without a late drive surviving the
release bound, and must not spoil the next correctly framed command.
After deselection, hold SCLK
at its current high or low level until the next frame: no trailing clocks may
be necessary for release. Select abort command patterns that exercise both
MISO values and stale partial RX state. Follow each abort with a different
valid command. Record the exact external event time, observed MISO release,
next decoded reply, engine status, UART decode, and trace comparison.

The command/reply boundary matters because COPY, COUNT, SHIFT, input sampling,
and cleanup execute between polling branches. Merely aborting in a long idle
wait would not establish that those paths recover. Keep enough raw pin trace
to audit the claimed placement rather than inferring placement from a test
case name.

## Controls and disproof

1. Run the preserved original SPI target on the same unchanged RTL and normal
   valid traffic at its documented supported timing. It must echo correctly.
2. Run that original target through interrupted traffic without further SCLK.
   Its blocking SCLK waits and single-transaction PAUSE are documented limits.
   Retain the cases where it fails release or automatic rearm as expected
   negative controls. This is a comparison with our earlier example, not a
   claim of superiority over capable SPI peripherals or other GitHub projects.
3. Compare concurrent UART with an isolated run using the same UART words,
   start alignment, duration, and external stimuli. Check output-enable as
   well as decoded bytes; buffering a correct string is not enough evidence
   of unchanged timing.
4. Do not accept a release caused by watchdog expiration as CS recovery. The
   CS-abort test interval must leave at least the 16-clock release allowance in
   the active watchdog budget, and
   the recovering engine must remain running without fault or host repair.
5. Preserve failed cases, timing failures, raw output, exact program words,
   source hashes, command lines, and tool versions. If any accepted-contract
   case misses the release bound, misreads a next frame, drives the wrong pin,
   loses UART framing, or changes the peer trace, reject the candidate claim.
   Keep flex-v3 as the submission baseline.

## Characterize the cost without moving the goalposts

Separately sweep equal high/low phases of 4, 6, 8, 10, 12, 16, 20, 24, and 32
core clocks, with the recorded external phases and command patterns. Preserve
incorrect bytes, missing drive, setup/hold failures, and watchdog faults as
observations. Do not advertise the first passing test point as a supported
minimum. A tighter published bound would require its own complete timing
contract and adequate boundary coverage.

Report the extra instruction words and the conservative rate alongside the
recovery benefit. If the firmware fits but recovery costs more timing margin
than a useful peer can allow, that is an unfavorable practical result. RTL
simulation can establish the bounded digital behavior here; it cannot validate
manufactured silicon, board wiring, electrical contention during the allowed
release latency, or physical clock-domain failure rates. Matching the unchanged
RTL to the qualified release preserves the existing circuit evidence; it does
not silently turn this new program into a new measured hardware result.
