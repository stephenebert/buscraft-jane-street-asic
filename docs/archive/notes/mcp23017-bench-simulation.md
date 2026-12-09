# What the animated bench does and does not demonstrate

**October 2 follow-up:** the separate [MCP board preparation](mcp23017-board-review.md)
now supplies an FPGA profile with IRQ/policy pads, portable MCU host/controller
code, cross-built Pico images and a recorder with those channels. The actual
wrapper and C workload pass 18 digital cases. This closes the implementation
gaps listed below; physical wiring, electrical behavior and MCU execution
timing remain unmeasured. The original animation is still a replay of its
earlier core-only evidence, not a video of the new hardware running.

The [reviewer viewer](../../../demo/mcp23017-effect/README.md) replays recorded digital
RTL results. Its blocks show intended physical roles: a model host, an FPGA
running the chip design, a controller running the diagnostic/handler sequence,
and a passive recorder. Motion is slowed for explanation; the recorded cycle
counts, bytes and interrupt outcomes are the evidence.

This can show the behavior we expect before buying parts. It does not simulate
the electrical characteristics of a purchased board, USB power sequencing,
wire capacitance, analog thresholds, metastability or real MCU service time.
The 450 ns result is measured in the ideal 20 MHz digital simulation, not on
a board. No bench video or physical measurement exists for this application.

## Gaps identified before the separate board profile

The earlier [EEPROM fixture](eeprom-hardware-plan.md) uses a ULX3S FPGA board
and three RP2040 Pico H roles. It is not a completed fixture for this case.
The current [FPGA wrapper](../../../fpga/ulx3s/ulx3s_io.v) exposes only core P0/P1 as
SDA/SCL and ties the receive values for P2/P3 high. It discards the P2 IRQ
output. Loading the new program into that image would therefore hide IRQ and
force the P3 policy high; selecting the preserving interpretation would not
work as demonstrated.

The earlier host uses all 26 exposed Pico GPIOs, including GP28 for the clock
probe. It needs an allocation change for the new policy output. IRQ could be
observed by the controller and recorder without adding another host input,
but those routes have not been mapped or qualified. Repurposing a calibration
pin would also require redesigning and checking the calibration procedure.
The current host and controller firmware implement the EEPROM interaction,
not the MCP23017 diagnostic-read and IRQ-handler path.

The eight-channel recorder currently captures SDA, SCL, trigger, clock probe,
DONE, request, ACK and reset. It has no IRQ/policy channels. A new channel map
and matching decoder are necessary; simply increasing capture width also
changes its memory and acquisition budget.

## Gates used for the board implementation

1. Create a separate FPGA profile exposing P2 IRQ and P3 policy, with verified
   board pins, reset/output behavior, routing and timing. Preserve the EEPROM
   profile and its historical evidence.
2. Allocate the host/controller/recorder GPIOs and port the effect-aware model
   and native diagnostic workload to the local MCU harness. Validate policy
   setup, byte-boundary timing, freshness, capture and timeout behavior.
3. Simulate that actual wrapper and MCU-facing protocol, including the old
   and fixed paths, preserving selection and stale-input refusal. Check board
   voltage/pad assumptions against the selected revision and electrical limits.
4. Then assemble the inspected fixture and measure actual bus rise times,
   interrupt timing and delivered notifications, keeping failed captures too.

The current animated diagram deliberately provides no header numbers or
ready-to-connect wiring. Its purpose is to explain the experiment while the
board adaptation remains an engineering task. The reviewer package can be
used now without purchasing these parts.
