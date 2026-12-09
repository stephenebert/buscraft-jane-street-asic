# A concrete Linux host and continuous-clock arming path

Implementation reviewed October 4, 2026; hardware guidance updated October 9.
The reference host is a
Raspberry Pi 4 Model B. There is an implemented host adapter and board-side
arming controller, with separate execution tests for their important parts.
**The ETR board family is confirmed; the exact delivered hardware and CMOS5L
electrical limits still need qualification. The complete physical setup has
not been assembled or executed.**

The October 9 organizer FAQ (`docs/organizer-faq-2026-10-09.md`, not included) specifies the latest
ETR demo board and 3.3 V board I/O. It does not supply characterized CMOS5L pad
limits or an exact carrier/breakout revision. Revision 3.3 remains the reviewed
carrier reference, not a confirmed delivered revision. The
[October 4 source review](final-shuttle-status-2026-10-04.md) is preserved as a
historical record; its TTIHP27a schedule match remains an inference rather than
a confirmed shuttle assignment.

## What the implementation adds

The Pi owns the real I2C controller and Linux interrupt handling. Its GPIO2/3
connect to the MCP23017 and ASIC's SDA/SCL observation pins. GPIO17 receives
the shared parent interrupt through a separate AND function; GPIO27 generates
the other interrupt source. MCP INTA and GPIO27 each have their own gate input,
so two push-pull outputs are not connected together. The ETR's RP2350 owns
ASIC reset, selection, loader and 20 MHz project clock.

```mermaid
flowchart LR
  Pi["Pi 4: Linux driver and application"] -->|"I2C SDA/SCL"| MCP[MCP23017]
  Pi -->|"GPIO27: other interrupt"| Gate["AND gate"]
  MCP -->|"INTA"| Gate
  Gate -->|"GPIO17: parent IRQ"| Pi
  Pi <-->|"USB: arm and result receipts"| RP["ETR RP2350"]
  RP -->|"loader, reset, continuous 20 MHz"| ASIC["Protocol-emulator ASIC"]
  Pi -.->|"I2C observed on P0/P1"| ASIC
  ASIC -->|"P2 stimulus to GPA0"| MCP
```

The [host implementation](../../../experiments/linux_host_bridge/README.md) includes
a Pi device-tree overlay, a kernel module that shares the parent interrupt,
and a userspace runner. It configures MCP GPIO7/15 output-low and requests the
GPA0 rising event through Linux's real GPIO interface. The second-source
handler releases GPIO27 locally. The module enforces a generation token,
exclusive ownership, and an absolute monotonic trigger deadline.

The [continuous board controller](../../../demo/asic-bringup/continuous.py) switches
to PWM while reset is asserted, verifies the SDK's 20 MHz frequency readback,
and loads the complete program with the clock running. An ARM acknowledgement
names the program hash, SDK and declared board. The Pi starts its conservative
20 ms lease **before** sending ARM; a delayed USB reply is rejected. The
kernel checks the deadline again immediately before asserting its source, so
being descheduled after a userspace check does not authorize a late trigger.

After sending ARM, the RP locally samples and latches P2. It does not depend
on a later USB poll to notice the event. It requires a clean running status
and an observation before 50 ms, inside the program's 52.416 ms watchdog.
A missing/late stimulus invalidates the fixture attempt; it is not evidence
of a driver bug. A later status fault is reported separately and is not
retroactively called a missing stimulus or assigned an unproven cause.

This is a protocol for **detecting and rejecting missed deadlines**, not a
promise that every Linux/USB scheduling attempt meets them. Sampled P2 alone
also does not prove which physical I2C bit coincided with the edge. A real
bench must record the bus and stimulus to establish that timing.

Keep the ASIC selected for the whole armed attempt. Shuttle deselection powers
the design down; its program and execution state cannot be retained. After a
deselection or power interruption, cancel the old host attempt, create a new
board controller, run controlled startup and reload before arming with a new
host generation token. A previous ARM acknowledgement or loader session is
no longer valid. The RTL's powered `ena=0` retention test does not model a
power cycle.

## Executed evidence

The following tests have different boundaries. Their results must not be
combined into a claim that an entire physical Raspberry Pi bench was simulated.

| Test | What executes | What it establishes |
| --- | --- | --- |
| Complete Linux physical pin profile | Three fresh ARM64 Linux boots, authentic historical driver versions, actual RTL and digital MCP | GPIO7/15 output-low still produces the expected old/intermediate/complete-fix distinction. Wire decoding confirms `IODIR=0x7f7f`, `OLAT=0`, `IOCON=0x08`. |
| Physical host module kernel test | The actual new module inside Linux, with a virtual GPIO/level-interrupt platform | Deadline/generation refusal, exclusive ownership, real IRQ dispatch and source release, cancellation and descriptor-close cleanup. |
| Continuous board controller | MicroPython-compatible controller under CPython through an SDK-shaped adapter and real RTL with a free-running oscillator | Program loading, timely autonomous stimulus, late-attempt rejection and actual watchdog expiry during an explicit modeled host delay. |
| Pi overlay and host application checks | Native source compilation, device-tree application and injected transcript tests | API/layout agreement, resolved pin/IRQ configuration and rejection of inconsistent or late receipts. |

The pin-profile evidence is at `build/linux-physical-profile-01`. All three
cases passed the independent observer and five altered-evidence controls were
rejected. The old driver records zero rising notifications; the intermediate
fix records zero and blocks its later read; the complete fix records one and
completes the read. Its kernel/IPC waiting still advances no RTL time, so it
supplies configuration evidence rather than a physical scheduling claim.

The module evidence is at `build/linux-host-kernel-test-03`. Sixteen scenario
checks plus completion, source-preservation, modeled-wire and shutdown checks
passed. The fixture independently records exactly one source assertion and
release. This test executes the actual module, but its GPIO wires and interrupt
controller are virtual; it contains no Pi peripheral model, MCP, USB or ASIC.

The final continuous-controller evidence is at `build/continuous-board-05`.
All 125 bound source files match. The observer reconstructs four exact uploads,
finds two P2 edges 224.001 ns after the selected INTFB falling edge, and checks
9,904 continuously clocked intervals. A deliberate 60 ms host delay includes
more than 1.2 million clock edges and ends with a real RTL watchdog fault and
released outputs. Five altered-evidence controls are rejected. The earlier
runs are preserved, including the test that exposed MicroPython's missing
`sys.stdout.flush()` method; the final server works without that method.
The controller executes under CPython with an SDK-shaped adapter in this test,
not inside a MicroPython VM or a physical RP2350.

The Pi source/overlay evidence is at `build/linux-host-bridge-02`. Its overlay
applies to the pinned real Pi4 base device tree; controller pinmux, interrupt
routing and pull settings resolve correctly. C and Python ioctl layouts match,
and all 20 host/protocol/preflight tests pass. The actual module binary is the
same binary exercised by the final kernel test. Current source hashes and
report hashes are bound by [the completion receipt](../../../results/linux_host_bringup.json).

## What this does and does not make ready

The code and pin plan now make the proposed physical setup concrete enough to
review and reproduce in the stated simulations. Production RTL, the existing
64-word firmware behavior and previous evidence are preserved. The historical
Linux defects are demonstrated using disposable virtual guests; physical
bring-up should use a fully fixed MCP driver. A blocked historical driver can
also block descriptor cleanup, which the physical runner cannot repair.

Before attaching manufactured hardware, the remaining work is to bind the
plan to the organizer's final shuttle/breakout/carrier and electrical limits;
build against the selected Pi kernel; verify actual installed configuration;
and measure levels, clock and I2C timing on the assembled bench. The Pi already
has I2C pull-ups: effective resistance must include them. Nominal 83,333 Hz
configuration does not automatically reproduce the earlier delay experiment's
framing guards. The candidate gate and its unmeasured input-side margins are
spelled out in the source review.

There is no physical execution, analog signoff, manufactured-silicon result,
human usability result or selection guarantee in this supplement. No parts
were purchased, no remote machine was used, and no external inquiry was sent.
