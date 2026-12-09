# One circuit, different downloaded programs

The reason to fabricate this design is that its pin behavior can change after
fabrication. The instruction memory is writable through the public host
interface: a host stops execution, downloads a program, then starts it. Keep
the core clock running for loader handshakes. No RTL
edit, resynthesis or routing is required to replace that program. The present
implementation has 64 × 16 instruction bits, four protocol pins and a 20 MHz
core clock within 6×4 Tiny Tapeout tiles.

The demonstrations below use that same production RTL. The trigger repair also
runs on the exact retained routed netlist. These are separate fixtures and
programs; we have not demonstrated a physical chip switching between them.

| Downloaded program | What it does | Instructions | Evidence and boundary |
| --- | --- | ---: | --- |
| [UART receiver](../../../demo/uart-ft232r/README.md) | Captures an isolated 3-Mbaud 8N1 command byte; checks start and stop, then provides host readback. | 16 | Public-loader RTL and separate instruction-model observations, source-derived rate/phase matrix and malformed-frame controls. No sustained-stream buffering or measured FT232R link. |
| [Mode-0 SPI target](../../../demo/capability/README.md) | Captures a command and produces its reply under the declared peer timing contract. A downloaded schedule repair meets a previously missed response deadline. | 28 | Public-loader RTL, independent pin observations, separate model and bounded timing argument. No other SPI modes or universal controller compatibility claim. |
| [Bounded I2C EEPROM exchange](../../../demo/eeprom-breakpoint/README.md) | Holds before a disputed ACK/NACK, then continues with the host-selected EEPROM interpretation. | 58 | Public-loader RTL, historical Zephyr C helpers and saved-wire audits. Host software supplies framing/model decisions; this is a one-byte workload, not a complete EEPROM in 58 words. |
| [MCP23017 interrupt-effect breakpoint](../../../demo/mcp23017-effect/README.md) | Holds a read whose two interpretations return the same byte but clear the interrupt differently. | 63 | Public-loader RTL and historical Linux C excerpts with transport/scheduling shims. Device models remain on the host. |
| [Autonomous input trigger](repair-routed-review.md) | Recognizes a selected I2C transaction and generates a peripheral input at its configured edge, without another host command after arming. | 61 → 64 | Both images run on the same RTL and the same routed netlist. The repair rejects a short read that fooled the original. Functional cell models; no SDF. |

Exact program words and source identities are retained in each generated
chapter. The reviewer run checks source bindings, so a result from a different
core revision cannot silently stand in for the release being reviewed.

## The strongest demonstration: repair firmware, keep the circuit

Our 61-word trigger counted clock edges across a one-byte NACK/STOP boundary.
Later, unrelated traffic could supply the remaining edges and cause a false
input event. The 64-word repair checks the NACK and returns to searching for a
new START. The repair occupies all available instruction words.

| Program | RTL histories qualifying | Routed histories qualifying |
| --- | ---: | ---: |
| Original 61-word control | 96 / 120 | 96 / 120 |
| Repaired 64-word image | 120 / 120 | 120 / 120 |

The workload includes unrelated traffic, short reads, STOP, repeated START,
two bus rates and three phases. All 240 corresponding RTL/routed trace pairs
are byte-identical, including the original program's 24 failures in each
representation. The known failure stays in the release as a negative control.
The [routed replay review](repair-routed-review.md) records the exact netlist,
program identities, physical-input binding and independent public-wire audit.

This is direct evidence that a behavioral defect can be repaired by downloading
new instructions into this implemented circuit. It is not a claim that arbitrary
protocols fit, every deadline can be met or fabricated silicon has been tested.
The I/O and instruction limits still apply; there is no stream buffer or bank of
concurrent protocol engines. Stop before replacing an image, and follow the
[startup contract](asic-reset-interface.md) after reset or project reselection.

## Reviewer route

Run the [consolidated reviewer command](../../../demo/submission/README.md):

```sh
./demo/submission/run.sh --fresh-runtime
```

The first page maps the downloaded programs to their evidence and shows the
original-versus-repaired routed result from that run's report. Follow the UART,
SPI and EEPROM chapters for protocol breadth, then the routed chapter for the
firmware repair. The complete Linux supplement supplies the application context.
The [OCaml example](../../../demo/ocaml-trigger/README.md) is an optional typed host
client of the existing recipe checker; it adds no new chip instructions.

Existing accepted archives keep their original source and result identities.
Changing this presentation does not rerun those experiments or certify a new
release. The generated completion receipt identifies an actual accepted run.
Physical pad behavior, board interoperability and manufactured silicon remain
unmeasured.
