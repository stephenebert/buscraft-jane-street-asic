# Historical 20 MHz bring-up review

These historical checks support a controlled first bring-up of Buscraft. They do not
guarantee the manufactured chip or an assembled Linux bench. The circuit is
the frozen `39baefd` baseline; the work described here changes setup
instructions and adds a separate simulation experiment.

For the integrated 40 MHz circuit, use the [current hardware contract](../../current-hardware.md),
[verified-upload guide](verified-upload-and-replies.md) and
[board integration review](current-board-review.md). The delay matrix below has
not been remeasured on hardware or relabeled as a 40 MHz result.

## What has already been exercised

| Layer | Evidence | Boundary |
| --- | --- | --- |
| Routed chip | [Placement, routing, three-corner extracted timing and nine official prechecks](../reviews/pin-routing-physical-review.md), at the recorded 20 MHz target. | Block-level constraints; no final pad/package/board signoff. |
| Reset, loading and clock control | Board adapters against public RTL pins (`experiments/continuous_board/README.md`, not included), including route readback, continuous clocks, host delays, timeout and output release. | SDK-shaped I/O under CPython; no RP2350 or MicroPython VM execution. |
| Linux host | [Real kernel/driver and host-adapter checks](linux-host-bringup-review.md). | Separate virtual fixtures; not a single physical Pi/ETR/MCP system or a real-time USB model. |
| External signal delays | [Frozen-baseline experiment](../../../experiments/flex_board_envelope/README.md). | Declared RC thresholds and propagation delays, not characterized silicon or measured wiring. |

The older [board-delay experiment](../../../experiments/board_envelope/README.md)
used the single-engine design. Its results remain historical evidence; the
new experiment uses Buscraft and its own observations.

## New delay experiment: observed results

All 144 simulations completed: 72 main histories and 72 matched UART-only
references. The matrix covers both engine assignments, three clock phases,
two read histories and three loading profiles, on RTL and routed cells.

| Check | Result |
| --- | --- |
| Main histories within the declared envelope | 48/48 passed functional and electrical checks. |
| Deliberately excessive RC loading | All 24 rejected by the electrical checks, despite functional success. |
| RTL versus routed public traces | All 72 pairs matched exactly, including reference runs. |
| Concurrent versus isolated UART | All 72 pairs matched output/enable edges and start/end epochs; 936 complete frames in each set. |
| Observer controls | All nine detected the intended bad observation or unacceptable loading. |

The accepted profiles used 100 pF / 4.7 kΩ and 200 pF / 4.935 kΩ. The rejected
profile used 400 pF / 4.935 kΩ: its modeled 30–70% rise time was 1.673 µs,
above the 1 µs screen. Its working trigger therefore did **not** qualify the
connection. Among accepted cases, projected GPIO recognition left at least
5.856 µs before the selected SCL rising edge and occurred at least 0.775 µs
after the opening falling edge. The minimum projected IRQ margin was
58.950 µs. These minima occur in different cases. They are conditional results
from the declared delay model, not measured chip margins.

The [result record](../../../results/flex_board_envelope.json) binds the source
snapshot, physical inputs and evidence archive (`results/flex_board_envelope_evidence.tar.gz`, not included).
The [restoration receipt](../../../results/flex_board_envelope_verification.json)
records a fresh-directory re-audit of the saved traces, controls and deployment
check. To repeat it, run the command below in the original engineering checkout with that archive present. To check the submitted chip, use the [50 MHz replay instructions](../../current-release.md#check-the-tagged-checkout).

```sh
python3 -B tools/flex_board_envelope_evidence.py
```

Restoration does not execute the simulator. The
[experiment guide](../../../experiments/flex_board_envelope/README.md#run) gives the
separate command for new simulation.

![Delayed digital edges around an observed trigger](../../figures/board-delay/delayed-edges.png)

One routed-cell case, with declared 100 pF / 4.7 kΩ loading. The event lands
inside the selected bit window while UART continues. The
[figure source and limits](../../figures/board-delay/README.md) identify the raw
observations; this is a digital simulation, not an oscilloscope capture.

## Setup errors found and repaired

The continuous-clock deployment list omitted `routing_host.py`. A board with
only the listed files would fail when constructing its Buscraft controller.
Both [manual](../../../demo/asic-bringup/README.md) and
[continuous-clock](../../../demo/asic-bringup/CONTINUOUS.md) guides now list the helper.

The continuous-clock example also allowed engine 1 to claim UIO1 without
releasing engine 0's default reservation. The corrected example gives each
engine a valid map within its default reservations. Cross-bank configurations
still require the documented explicit release by the stopped peer.

The optional UART peer example now supplies the pin map and write permission
that Buscraft requires, before starting the server or arming the trial. The
controller already enforced this; the abbreviated instruction was incomplete.

An isolated deployment check copied the exact six listed files, checked their
imports and actual constructor preflight, verified the firmware hash, and
compared the example's routes with the RTL's default reservations. Removing
the helper reproduced the import failure. Repeating the check from the saved
source snapshot produced the same result. This is a CPython and source check,
not execution on the board.

## What the delivered hardware still needs

The organizers' clarification (`docs/organizer-faq-2026-10-09.md`, not included) identifies the ETR
board family and 3.3 V board I/O. Before connecting the external fixture, bind
the delivered carrier, breakout, shuttle project name and SDK version to the
instructions, and confirm the final pad and supply specifications. Board I/O
voltage alone does not establish input thresholds, permissible loads or power
sequencing.

Start with the [isolated manual-clock smoke test](../../../demo/asic-bringup/README.md),
then establish the continuous clock and intended routes before attaching the
live application. Confirm that the board controller drives no UIO pins, that
the selected engine drives only its declared event pin, and that STOP/reset
release it. Physical deselection loses state: restart, reconfigure and reload.

For the Linux example, the [host guide](linux-host-bringup-review.md) also
requires the correct MCP23017 direction configuration, separate inputs to the
IRQ-combining gate, and a fresh arming receipt. Measure the actual clock, bus
rise/fall times, framing and event placement. The synthetic bus schedule does
not establish the Raspberry Pi controller's physical waveform or scheduling.

## Why this is not full dynamic timing simulation

The available Icarus simulator can apply some propagation delays but does not
honor the needed SDF timing checks. The retained
[capability probe](../../../experiments/sdf_feasibility/README.md) demonstrates that
limitation. Functional routed replay and extracted static timing therefore
remain separate evidence. Adding assumed wire delays does not turn either
into a complete pad, package, power, metastability or silicon model.
