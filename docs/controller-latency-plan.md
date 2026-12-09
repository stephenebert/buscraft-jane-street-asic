# Controller latency experiment

This plan was written before running the new measurements. It evaluates the
existing controller and an isolated timing change; it does not alter the frozen
hardware or deployed controller.

## Question and decision

Does upload or arming latency justify changing the released controller?

Measure cold startup, route configuration, peer setup, selected-engine upload,
and preloaded ARM separately. Also report a complete cold-to-armed operation
with the UART peer running. A faster isolated step alone is insufficient to
justify changing the default: absent an application deadline, require at least
10% improvement in the complete operation and unchanged observed behavior.
This is an engineering decision threshold, not a competition criterion.

The candidate reduces the continuous loader's minimum requested wait from
2 microseconds to 1 microsecond in an experiment-only subclass. Keep validation,
ownership checks, route readbacks, ACK polling and reset behavior intact. Do
not change the RTL or silently modify the production controller.

## Measurements and controls

- Run the deployed Python controller against the frozen RTL through the
  existing board-shaped socket facade. Exercise CPython and Unix MicroPython;
  use a 128 KiB MicroPython heap.
- Measure replacements of 1, 16, 53, 64 and 128 instruction words. Clearly mark
  synthetic upload probes; only execute valid programs. Use the actual
  64-word MCP trigger for the complete load-and-arm operation.
- Count acknowledged loader frames independently at the public pins. Observe
  the trigger output and peer UART independently of controller receipts.
- Separate modeled elapsed time, explicit requested waits, API counts, and
  host wall time. Socket and simulator wall time is not board latency.
- Compare both wait settings at modeled API costs of 50, 250 and 1,000 ns,
  with selected initial clock phases. These costs are sensitivity assumptions,
  not measurements of the Tiny Tapeout SDK. Phase sampling is not a timing
  closure proof.
- Retain failed runs and discrepancies. Bind results to source hashes and
  record that the frozen RTL and deployed controller remain unchanged.

## Predictions from source inspection

For a healthy first-poll ACK, replacing N words uses `6N + 13` frames,
including four routing-readback frames. Each frame requests two waits. At the
existing 2 microsecond wait floor, requested waits alone total 1.588 ms for
64 words and 3.124 ms for 128 words.

The current facade also charges each API call a modeled delay. At 250 ns per
call, source inspection predicts approximately 4.0685 ms for a 64-word
replacement, 8.0045 ms for 128 words and 72.75 microseconds for preloaded ARM.
These predictions must be checked against the observations. Startup includes
30 ms of deliberately requested millisecond delays, so a large percentage
improvement in upload may have a small effect on a cold operation.

## Limits

This is functional RTL simulation, without SDF delays. Unix MicroPython is not
the board's RP2 port or its firmware. GPIO access, USB transport, interpreter
execution, scheduling and real sleep timing are not characterized by this
model. There are no new board or silicon measurements. Even a successful
candidate requires board timing and controller failure-path checks before
adoption; the released controller remains the default for this study.
