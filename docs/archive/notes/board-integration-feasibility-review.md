# A more realistic path to the first physical test

October 4, 2026 (America/Los_Angeles). The current chip and firmware pass a
declared board-delay sensitivity experiment, and a new board-side loader has
been exercised against the actual production RTL. This strengthens conditional
physical feasibility. It is not an assembled setup or a manufactured-chip test.

## What ran

**The delay experiment executed 252 cases.** It used the unchanged 64-word
trigger, both production RTL and the exact saved routed CMOS5L circuit, seven
traffic histories, three clock phases and six loading profiles. Its observer
accepted all 210 cases in the five intended profiles and rejected all 42 cases
in the deliberately excessive-load profile. All 126 corresponding RTL/routed
trace pairs were byte-identical.

The line model uses 4.7 kΩ pull-ups with selected ±5% resistor corners, separate
SDA/SCL capacitances of 50–200 pF for accepted profiles, and a 400 pF control.
It converts RC charging into separate receiver threshold-crossing delays,
adds assumed chip input/output delays, and checks a 450 ns peripheral
register-recognition bound. The bus uses 6 µs high/low commands, about 83.3 kHz,
and 7 µs framing guards. This is slower than a nominal 100 kHz controller.

| Observation across accepted profiles | Smallest margin or worst value | Required bound |
| --- | ---: | ---: |
| Modeled SCL high duration | 4.711484 µs | at least 4.0 µs |
| Modeled data setup | 1.358613 µs | at least 0.250 µs |
| Calculated 30–70% rise time | 0.836283 µs | at most 1.0 µs |
| Projected GPIO recognition before the next selected data-clock rise | 5.197129 µs remaining | must arrive before that rise |

The rejected profile has approximately 1.673 µs rise time and only 3.123 µs
of modeled SCL high time. Its digital trigger still works in all 42 executions.
That deliberately unfavorable example demonstrates why a passing logical
simulation alone must not qualify a physical bus.

Eight separate altered-evidence challenges were rejected, including coherently
moving the event one bit early or late and corrupting both overload traces
identically. Source, loaded-image and compile-input checks bind the replay to
the unchanged production circuit. The first sequential run was interrupted to
use three local simulation workers; its partial evidence remains. The revised
observer handles unordered worker receipts and prevents malformed evidence
from counting as a successful rejection. Its separate source snapshot and
revision notice preserve these changes without changing the acceptance plan.

**The new board loader passed an independent RTL audit.** The exact startup
helper and new MicroPython-compatible loader ran in a normal Python process
against a socket-backed SDK-shaped interface. The RTL supplied ACK, status and
output values. The interface used the actual pinned SDK dependency's
`LogicArray` representation rather than plain integers.

The final run reconstructed 161 acknowledged commands and images of 64, 3, 3
and 1 words from 1,899 public-pin records. It exercised program replacement,
changed output behavior, STOP, stopped-clock reset/reload, invalid images,
invalid trailing instructions, ACK timeout, wrong drive ownership and changed
project selection. All 98 retained source hashes matched; four copied-evidence
corruptions were rejected. A separate reviewer reproduced the audit and checked
that invalid declarations and images fail before board access or commands.

## Practical issues this work caught

- The SDK installs input pull-downs. The new loader explicitly removes the
  ACK/protocol input pulls; input direction alone was insufficient.
- Some SDK docstrings show stale `uio_inN` pin names; actual runtime attributes
  are `uioN`. Following into the SDK also exposed typed byte values requiring
  explicit integer conversion. Earlier permissive simulation attempts remain
  retained and are not used as evidence of SDK compatibility.
- Our SDA/SCL pins differ from the generic Tiny Tapeout I2C Pmod assignment.
  The [connection contract](board-integration-contract.md) now gives individual
  ETR 3.3 connector nets and ownership.
- The historical Linux configuration uses push-pull INTA. A second interrupt
  source needs separate combining logic or a separately qualified open-drain
  configuration; its output cannot simply be joined to INTA.
- The current MCP23017 datasheet requires GPA7/GPB7 configured as outputs.
  A physical-target setup must reserve and configure them, qualifying a
  separate case from the earlier all-input Linux simulation.

The last two items are documented physical adaptations, not silently repaired
in the previous Linux experiment. Component facts and exact source revisions
are in the [electrical source review](board-delay-envelope-sources.md).

## Proposed physical roles

```mermaid
flowchart LR
  RP["ETR controller: loader, reset, clock"] --> ASIC["Fabricated protocol chip"]
  Linux["Separate Linux host"] <-->|"SDA / SCL"| MCP["MCP23017"]
  Linux -. "bus observation" .-> ASIC
  ASIC -->|"P2 stimulus"| MCP
  MCP -->|"INTA"| Gate["Compatible active-low IRQ combiner"]
  Other["Controlled second IRQ source"] --> Gate
  Gate -->|"shared parent IRQ"| Linux
```

This is a proposed role diagram, not a completed schematic or Linux board
adapter. The initial chip smoke test is simpler: use the
[manual-clock loader instructions](../../../demo/asic-bringup/README.md) and two
small programs to observe P2 high, then low, then released. It needs no Linux
interrupt fixture. The hardware operator must supply the actual shuttle project
identity, verified pin mapping and compatible electrical hookup.

## What this establishes, and what remains

The demonstrated claim is: **the unchanged chip has a working digital
board-control path and preserves the trigger behavior within the declared
line-delay envelope, including explicit rejection of excessive loading.**

The RC model is not SPICE, transistor-level pad simulation or an extracted
board model. ASIC threshold choices and 0–100 ns added delays are sensitivity
assumptions. GPIO/IRQ bounds are projections, not a full nonideal MCP model.
The routed cell simulation remains functional without SDF; earlier block
static timing is separate supporting evidence. These assumptions need to be
checked against the actual shuttle and measured assembly.

The loader test covers manual-clock smoke tests. It does not execute the
entire SDK or RP2350 CPU, or implement the handover to a continuous application
clock. Reproducing the complete Linux example physically also needs a selected
host's I2C/GPIO adapter, other-source handler, corrected peripheral configuration
and coordinated arming. The 52.416 ms watchdog runs continuously at 20 MHz;
the prior QEMU experiment paused RTL time during software waits and cannot
certify this real scheduling budget.

Final shuttle identity, pad/supply limits, physical continuity and waveforms,
and those host-specific integration steps remain open. The new evidence makes
the setup more concrete and catches preventable mistakes; it cannot guarantee
that a future unmeasured chip or arbitrary board assembly will work.

## Evidence and reproduction

- [Delay experiment and reproduction](../../../experiments/board_envelope/README.md):
  `build/board-envelope-02/audit-v2.json` and `audit-controls.json`.
- [Board-loader experiment](../../../experiments/asic_board_loader/README.md):
  `build/asic-board-loader-06/`, including its independent peer review.
- [Completion record](../../../results/board_integration_feasibility.json) binds these
  reports to source and records the retained limitations.

Everything ran locally on the CPU. Production RTL, the previous Linux
experiment, earlier release packages and the original working tree are
unchanged. This addition has not been pushed or published.
